"""Run only in the workflow's disposable, network-isolated Linux container."""
import http.server
import json
import os
import platform
from pathlib import Path
import re
import secrets
import socket
import sqlite3
import subprocess as sp
import tarfile
import threading
import time
import urllib.request
import uuid

ROOT = Path("/usr/local/x-ui")
ARCH = {"x86_64": "amd64", "aarch64": "arm64"}[platform.machine()]
XRAY = ROOT / f"bin/xray-linux-{ARCH}"
DB = Path("/etc/x-ui/x-ui.db")
SHIM = Path("/var/lib/xui-factor/shim-bin")
EMAIL = "fixture@example.test"
UID = str(uuid.uuid4())
HOST = "127.0.0.1"
PANEL = 20530
SERVER = 21001
CLIENT = 21002
ORIGIN = 21003
PAYLOAD = os.urandom(256 * 1024)


def wait_for(label, check, timeout=45):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if result := check():
            return result
        time.sleep(0.5)
    raise RuntimeError("Timed out waiting for " + label)


def listening(port):
    with socket.socket() as sock:
        sock.settimeout(1)
        return sock.connect_ex((HOST, port)) == 0


def factor(*args):
    print("factor", *args)
    result = sp.check_output(["factor", *args], text=True, timeout=30)
    print(result)
    return result


def api(token, route, body=None):
    req = urllib.request.Request(
        f"http://{HOST}:{PANEL}/panel/api/{route}",
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=15) as response:
        obj = json.load(response)
    if not obj["success"]:
        raise RuntimeError(f"{route}: {obj.get('msg')}")
    return obj.get("obj")


class Origin(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Length", str(len(PAYLOAD)))
        self.end_headers()
        self.wfile.write(PAYLOAD)


def counters():
    with sqlite3.connect(f"file:{DB}?mode=ro", uri=True) as db:
        return db.execute("SELECT up, down FROM client_traffics WHERE email=?", (EMAIL,)).fetchone()


def transfer():
    before = counters()
    with urllib.request.urlopen(f"http://{HOST}:{CLIENT}/probe", timeout=12) as response:
        assert response.read() == PAYLOAD, "VLESS payload mismatch"
    wait_for("3x-ui to record the download", lambda: counters()[1] >= before[1] + len(PAYLOAD))
    print("Panel counters", before, "->", counters())
    return counters()


def main(release_check=None):
    if {name for _, name in socket.if_nameindex()} != {"lo"} or (
        release_check is None and not Path("/.dockerenv").exists()
    ):
        raise RuntimeError("Use a fresh isolated test environment with loopback only")
    with tarfile.open("/panel.tgz") as archive:
        archive.extractall("/usr/local", filter="data")
    os.chdir(ROOT)
    XRAY.chmod(0o755)
    Path("x-ui").chmod(0o755)
    sp.run([XRAY, "version"], check=True)
    DB.parent.mkdir(exist_ok=True)
    os.environ.update(XUI_ENABLE_FAIL2BAN="false", XUI_DB_FOLDER=str(DB.parent))
    sp.run(["./x-ui", "setting", "-username", "fixture", "-password", secrets.token_hex(24),
            "-webBasePath", "/", "-port", str(PANEL), "-listenIP", HOST],
           check=True, stdout=sp.DEVNULL, stderr=sp.DEVNULL)
    output = sp.check_output(["./x-ui", "setting", "-getApiToken"], text=True, stderr=sp.STDOUT)
    token = re.search(r"(?m)^apiToken:\s*(\S+)", output)[1]

    # The stock panel blocks private destinations. Allow this local origin only
    # inside the isolated test network, keeping the panel's stats API enabled.
    template = {
        "api": {"tag": "api", "services": ["HandlerService", "StatsService", "RoutingService", "LoggerService"]},
        "inbounds": [{"tag": "api", "listen": HOST, "port": 62789, "protocol": "tunnel",
                      "settings": {"rewriteAddress": HOST}}],
        "outbounds": [{"tag": "direct", "protocol": "freedom", "settings": {
                          "finalRules": [{"action": "allow", "ip": ["127.0.0.1/32"]}]}
                      },
                      {"tag": "blocked", "protocol": "blackhole"}],
        "routing": {"rules": [{"type": "field", "inboundTag": ["api"], "outboundTag": "api"},
                              {"type": "field", "ip": [HOST], "port": str(ORIGIN), "outboundTag": "direct"},
                              {"type": "field", "network": "tcp,udp", "outboundTag": "blocked"}]},
        "stats": {}, "policy": {"levels": {"0": {"statsUserDownlink": True, "statsUserUplink": True}},
                                "system": {"statsInboundDownlink": True, "statsInboundUplink": True}},
    }
    with sqlite3.connect(DB) as db:
        db.execute("DELETE FROM settings WHERE key='xrayTemplateConfig'")
        db.execute("INSERT INTO settings(key,value) VALUES ('xrayTemplateConfig',?)", (json.dumps(template),))

    def start_panel():
        proc = sp.Popen(["./x-ui"])
        wait_for("panel", lambda: listening(PANEL))
        api(token, "inbounds/list")
        return proc

    panel = start_panel()
    api(token, "inbounds/add", {
        "remark": "fixture", "enable": True, "listen": HOST, "port": SERVER, "protocol": "vless",
        "settings": json.dumps({"clients": [{"email": EMAIL, "enable": True, "id": UID}], "decryption": "none"}),
        "streamSettings": json.dumps({"network": "tcp", "security": "none"}), "sniffing": "{}",
    })
    inbound = api(token, "inbounds/list")[0]
    wait_for("panel-managed Xray", lambda: listening(SERVER) and counters())
    origin = http.server.HTTPServer((HOST, ORIGIN), Origin)
    threading.Thread(target=origin.serve_forever, daemon=True).start()
    config = {
        "inbounds": [{"listen": HOST, "port": CLIENT, "protocol": "dokodemo-door",
                      "settings": {"address": HOST, "port": ORIGIN, "network": "tcp"}}],
        "outbounds": [{"protocol": "vless", "settings": {"vnext": [
            {"address": HOST, "port": SERVER, "users": [{"id": UID, "encryption": "none"}]}]}}],
    }
    Path("/tmp/client.json").write_text(json.dumps(config))
    client = sp.Popen([XRAY, "run", "-c", "/tmp/client.json"])
    wait_for("Xray client", lambda: listening(CLIENT))
    selector = ["--email", EMAIL, "--inbound-id", str(inbound["id"])]
    if release_check is not None:
        try:
            release_check(selector, lambda: api(token, "inbounds/list"))
        finally:
            client.terminate()
            panel.terminate()
            client.wait(timeout=10)
            panel.wait(timeout=20)
        return
    factor("enable", *selector, "--factor", "2")
    baseline = counters()
    raw = transfer()
    download = raw[1] - baseline[1]
    factor("tick")
    expected = tuple(2 * value - base for value, base in zip(raw, baseline))
    assert counters() == expected, (counters(), expected)
    factor("tick")
    assert counters() == expected, "repeat tick double-counted traffic"
    assert "traffic_applied" in factor("audit", "--email", EMAIL)
    factor("disable", *selector)
    panel.terminate()
    panel.wait(timeout=20)
    factor("shim", "enable", "--no-restart")
    os.environ.update(XUI_BIN_FOLDER=str(SHIM), XUI_FACTOR_REAL_XRAY_BIN=str(XRAY))
    panel = start_panel()
    wait_for("shim and Xray", lambda: listening(SERVER) and listening(62789))
    configs = list(Path("/run/xui-factor").glob(".xray-config-*"))
    assert len(configs) == 1, "expected one active shim config"
    baseline = counters()
    unfactored = transfer()
    assert unfactored[1] - baseline[1] == download, "disabled rule changed download size"
    factor("tick")
    assert counters() == unfactored, "disabled rule still billed"
    # Republish the policy while both the panel and backend stay up.
    factor("enable", *selector, "--factor", "2")
    factor("shim", "enable", "--no-restart")
    time.sleep(2)  # Allow the policy watcher and backend relabel RPCs to complete.
    baseline = counters()
    charged = transfer()
    assert charged[1] - baseline[1] == 2 * download, (baseline, charged, download)
    factor("tick")
    assert counters() == charged, "tick duplicated shim billing"
    factor("disable", *selector)
    factor("shim", "enable", "--no-restart")
    time.sleep(2)
    restored = transfer()
    assert restored[1] - charged[1] == download, "live disable did not restore 1x"
    assert configs[0].exists(), "unexpected shim restart during policy changes"
    panel.terminate()
    panel.wait(timeout=20)
    client.terminate()
    client.wait(timeout=10)
    factor("shim", "disable", "--no-restart")
    assert not SHIM.exists()
    print("PASS: live VLESS, 2x accounting, idempotency, audit, disable and shim restart")


if __name__ == "__main__":
    main()
