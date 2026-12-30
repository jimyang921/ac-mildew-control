"""Build the manual-install ZIP and its checksum. Usage: package.py [expected tag]"""

import hashlib
import json
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "custom_components" / "ac_mildew_control"


def main() -> None:
    version = json.loads((SOURCE / "manifest.json").read_text())["version"]
    if len(sys.argv) > 1 and sys.argv[1] != f"v{version}":
        sys.exit(f"Tag {sys.argv[1]} does not match manifest version {version}")
    files = sorted(
        path
        for path in SOURCE.rglob("*")
        if path.is_file()
        and "__pycache__" not in path.parts
        and not path.name.startswith(".")
    )
    target = ROOT / "dist" / f"ac-mildew-control-{version}.zip"
    target.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in [*files, ROOT / "LICENSE", ROOT / "docs" / "guide.md"]:
            # A fixed date makes the same source produce the same archive.
            entry = zipfile.ZipInfo(str(path.relative_to(ROOT)), (2026, 1, 1, 0, 0, 0))
            entry.compress_type = zipfile.ZIP_DEFLATED
            entry.external_attr = 0o644 << 16
            archive.writestr(entry, path.read_bytes())
    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    Path(f"{target}.sha256").write_text(f"{digest}  {target.name}\n")
    print(target.relative_to(ROOT), len(files), "integration files", digest)


if __name__ == "__main__":
    main()
