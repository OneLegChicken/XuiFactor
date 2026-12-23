"""Destructive installation checks for a clean, disposable GitHub runner only."""
import hashlib
import os
from pathlib import Path
import re
import subprocess as sp
import tempfile

import panel_e2e as panel

BIN = Path("/usr/local/bin/xui-factor")
LINK = BIN.with_name("factor")
UNIT = Path("/etc/systemd/system/xui-factor.service")
CONFIG = Path("/etc/xui-factor/config.json")
SHARE = Path("/usr/local/share/xui-factor")
EXPECTED = {
    "amd64": "f44e59550d355205e899da4763190bafb9bea53ee4c868da23b9c2e9126193f6",
    "arm64": "a554091908bf0b82cc47b76a8ba428a7a2bd53292ed0d6b265a86e9e81df7672",
}
README = (Path(__file__).resolve().parents[1] / "README.md").read_text()


def service(digest, version):
    for check in ("is-active", "is-enabled"):
        sp.run(["systemctl", check, "--quiet", UNIT.name], check=True)
    pid = int(sp.check_output(["systemctl", "show", "-p", "MainPID", "--value", UNIT.name]))
    assert pid and Path(f"/proc/{pid}/exe").samefile(BIN)
    assert LINK.samefile(BIN)
    assert hashlib.sha256(BIN.read_bytes()).hexdigest() == digest
    assert version in panel.factor("version").splitlines()[0]
    return pid


def lifecycle(selector, list_inbounds):
    home = Path(tempfile.mkdtemp())
    rc = home / ".bashrc"
    rc.write_text("# existing settings\n")
    marker = "# XuiFactor managed shortcut"

    candidate = os.environ.get("XUI_CANDIDATE_DIR")

    def run(action):
        command, = re.findall(r"^xf_script=.*\) " + action + r" && unset xf_script$", README, re.M)
        if action == "install":
            command = command.replace("https://github.com/OneLegChicken/XuiFactor/releases/download/v0.7.1/install.sh",
                                      "https://raw.githubusercontent.com/OneLegChicken/XuiFactor/2aa23defe2f347fba6945667834183fe7850a003/install.sh")
        elif candidate:
            command = f'source "{candidate}/install.sh" {action}'
        print("Testing", action, flush=True)
        # systemd runs the downloader on the host network. Panel and Xray
        # stay in their private loopback-only namespace throughout the test.
        check = "alias factor" if action != "uninstall" else "! alias factor 2>/dev/null"
        sp.run(["systemd-run", "--quiet", "--wait", "--pipe", "--collect",
                f"--setenv=HOME={home}", "/bin/bash", "-c",
                "set -eu\nshopt -s expand_aliases\nsource ~/.bashrc\n" + command +
                " || exit 1\n" + check + " || exit 1\n"], check=True, timeout=150)
        assert rc.read_text().count(marker) == int(action != "uninstall")

    raw = panel.transfer()
    run("install")
    pid = service(EXPECTED[panel.ARCH], "0.7.0")
    panel.factor("version")
    assert sp.check_output([LINK, "42"], text=True).strip() == "42: 2 3 7"
    saved = CONFIG.read_bytes() + b"\n"
    CONFIG.write_bytes(saved)
    backup = Path("/var/backups/xui-factor/fixture")
    backup.parent.mkdir(exist_ok=True, parents=True)
    backup.write_text("keep")
    panel.factor("enable", *selector, "--factor", "2")
    run("update")
    digest = os.environ["XUI_TARGET_SHA256"]
    assert service(digest, "0.7.1") != pid and CONFIG.read_bytes() == saved
    assert panel.counters() == raw and backup.read_text() == "keep"
    assert "state=active" in panel.factor("status")
    before = panel.counters()
    panel.transfer()
    expected = tuple(v + 2 * d for v, d in zip(before, raw))
    panel.wait_for("daemon to double measured traffic", lambda: panel.counters() == expected)
    panel.factor("disable", *selector)
    run("uninstall")
    for path in (BIN, LINK, SHARE, UNIT):
        assert not os.path.lexists(path), path
    for check in ("is-active", "is-enabled"):
        assert sp.run(["systemctl", check, "--quiet", UNIT.name]).returncode != 0
    assert CONFIG.read_bytes() == saved and backup.read_text() == "keep"
    assert "# existing settings" in rc.read_text()
    assert list_inbounds()[0]["id"] == int(selector[-1])
    assert panel.counters() == expected
    assert panel.transfer() == tuple(v + d for v, d in zip(expected, raw))
    print("PASS: verified release, systemd restart, preserved rule, 2x traffic, clean uninstall and 1x traffic")


if __name__ == "__main__":
    if os.getenv("XUI_DISPOSABLE_RUNNER") != "yes" or not __debug__:
        raise SystemExit("Requires an ephemeral Actions runner with assertions enabled")
    for path in (panel.ROOT, panel.DB.parent, CONFIG.parent, BIN, LINK, SHARE, UNIT):
        if os.path.lexists(path):
            raise SystemExit(f"Refusing to overwrite {path}")
    panel.main(lifecycle)
