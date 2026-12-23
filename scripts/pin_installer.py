"""Pin the release installer to both archives after packaging."""
from pathlib import Path
import hashlib
import re

version = Path("VERSION").read_text().strip()
script = Path("install.sh").read_text()
script, count = re.subn(r"version=v[0-9.]+", f"version=v{version}", script)
assert count == 1
for arch in ("amd64", "arm64"):
    package = Path(f"dist/xui-factor_v{version}_linux_{arch}.tar.gz")
    digest = hashlib.sha256(package.read_bytes()).hexdigest()
    script, count = re.subn(rf"(?<=arch={arch}\n            digest=)[a-f0-9]{{64}}", digest, script)
    assert count == 1
Path("dist/install.sh").write_text(script)
