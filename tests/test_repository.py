"""Release metadata must agree, so that HACS and Home Assistant accept the project."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "custom_components" / "ac_mildew_control"


def read(path):
    return json.loads((ROOT / path).read_text())


def keys(node, prefix=""):
    if not isinstance(node, dict):
        return {prefix}
    return set().union(*(keys(v, f"{prefix}/{k}") for k, v in node.items()), set())


def test_manifest_has_what_hacs_requires():
    manifest = json.loads((SOURCE / "manifest.json").read_text())
    for key in ("documentation", "issue_tracker", "codeowners", "name", "version"):
        assert manifest[key], key
    assert manifest["domain"] == SOURCE.name
    assert manifest["categories"] == ["climate.heat_pumps_air_conditioning"]
    names = list(manifest)
    assert names[:2] == ["domain", "name"] and names[2:] == sorted(names[2:])
    assert [p.name for p in SOURCE.parent.iterdir() if p.is_dir()] == [SOURCE.name]
    assert (SOURCE / "brand" / "icon.png").is_file()


def test_versions_agree():
    version = json.loads((SOURCE / "manifest.json").read_text())["version"]
    minimum = read("hacs.json")["homeassistant"]
    assert f"\n## {version}\n" in (ROOT / "CHANGELOG.md").read_text()
    assert f"homeassistant=={minimum}\n" in (ROOT / "requirements-test.txt").read_text()
    assert minimum in (ROOT / "README.md").read_text()


def test_translations_cover_the_same_texts():
    strings = json.loads((SOURCE / "strings.json").read_text())
    assert json.loads((SOURCE / "translations" / "en.json").read_text()) == strings
    chinese = json.loads((SOURCE / "translations" / "zh-Hant.json").read_text())
    # The Chinese file also translates the integration's own title.
    assert keys(chinese) - {"/title"} == keys(strings) - {"/title"}
