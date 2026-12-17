"""Version synchronization guard.

The integration version lives in several places that must move together at
every bump, otherwise the browser keeps a stale panel from cache:
manifest.json, the versioned static asset URLs in __init__.py, the asset
references inside panel.js, and the README release tables (RO + EN).
This test fails loudly when one of them is forgotten.
"""
import json
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).parents[1]
COMPONENT = ROOT / "custom_components/hyundai_controller"
VERSION_RE = r"\d+\.\d+\.\d+"


def manifest_version():
    return json.loads((COMPONENT / "manifest.json").read_text())["version"]


class VersionGuardTests(unittest.TestCase):
    def test_manifest_version_is_semver(self):
        self.assertRegex(manifest_version(), rf"^{VERSION_RE}$")

    def test_init_asset_urls_match_manifest(self):
        version = manifest_version()
        init = (COMPONENT / "__init__.py").read_text()
        for asset in (f"/hyundai_controller/panel-{version}.js",
                      f"/hyundai_controller/catalog-{version}.js",
                      f"/hyundai_controller/brand-icon-{version}.png"):
            self.assertIn(asset, init)
        # No stale versioned asset URL may remain.
        for found in re.findall(rf"/hyundai_controller/[\w-]+-({VERSION_RE})\.",
                                init):
            self.assertEqual(found, version)

    def test_panel_js_references_match_manifest(self):
        version = manifest_version()
        panel = (COMPONENT / "panel.js").read_text()
        # The panel imports the versioned catalog and shows its own version;
        # both must match the manifest or the panel breaks / lies.
        self.assertTrue(f"./catalog-{version}.js" in panel,
                        f"panel.js must import ./catalog-{version}.js")
        self.assertTrue(
            f"/hyundai_controller/brand-icon-{version}.png" in panel,
            f"panel.js must reference brand-icon-{version}.png")
        for found in re.findall(rf"catalog-({VERSION_RE})\.js", panel):
            self.assertEqual(found, version)
        for found in re.findall(rf"brand-icon-({VERSION_RE})\.png", panel):
            self.assertEqual(found, version)
        for found in re.findall(rf"v({VERSION_RE})", panel):
            self.assertEqual(found, version)

    def test_readme_tables_have_current_version_ro_and_en(self):
        version = manifest_version()
        readme = (ROOT / "README.md").read_text()
        rows = re.findall(rf"^\| {re.escape(version)} \|", readme,
                          flags=re.MULTILINE)
        self.assertEqual(len(rows), 2,
                         "README needs the current version in both the "
                         "Romanian and the English table")


if __name__ == "__main__":
    unittest.main()
