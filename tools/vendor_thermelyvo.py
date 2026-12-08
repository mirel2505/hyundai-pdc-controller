"""Materialize the pinned public GPL-3.0 ThermelYVO engine at build time.
No runtime downloads. Fail on unexpected upstream changes.
"""
from pathlib import Path
import argparse
import hashlib
import shutil
import subprocess

PIN = "d0c682d0bbc7e274f93ec8e4fccc7840553f349b"
ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "custom_components/hyundai_controller/thermelyvo_engine"


def replace(text, old, new, *, count=None):
    if old not in text or (count is not None and text.count(old) != count):
        raise RuntimeError("Unexpected upstream interface: " + old)
    return text.replace(old, new)


def build(upstream):
    upstream = Path(upstream).resolve()
    actual = subprocess.check_output(["git", "-C", str(upstream), "rev-parse", "HEAD"], text=True).strip()
    if actual != PIN:
        raise RuntimeError("Wrong upstream revision")
    source = upstream / "custom_components/irpat_efficiency"
    if TARGET.exists():
        shutil.rmtree(TARGET)
    shutil.copytree(source, TARGET, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    shutil.copy2(upstream / "LICENSE", TARGET / "LICENSE")
    shutil.copy2(ROOT / "tools/embedded_entry.py", TARGET / "embedded_entry.py")
    # Keep all pure calculations, history, stores and frontend. Isolate HA
    # runtime and WebSocket namespace; the original integration may coexist.
    path = TARGET / "const.py"
    path.write_text(replace(path.read_text(), 'DOMAIN = "irpat_efficiency"',
                            'DOMAIN = "hyundai_controller_thermelyvo"', count=1))
    path = TARGET / "panel.py"
    text = path.read_text()
    text = replace(text, "from .const import DOMAIN",
                   "from .const import DOMAIN\nfrom .embedded_entry import resolve_entry, runtime_entries, update_options", count=1)
    text = replace(text, "hass.config_entries.async_get_entry(", "resolve_entry(hass, ")
    text = replace(text, "hass.config_entries.async_entries(DOMAIN)", "runtime_entries(hass)", count=1)
    text = replace(text, "hass.config_entries.async_update_entry(", "update_options(hass, ")
    text = replace(text, '/irpat_efficiency_assets/', '/hyundai_controller/thermelyvo/')
    start = text.index('    if not runtime.get("panel_registered"):')
    stop = text.index("\n\n@callback\ndef async_remove", start)
    # Nested component only: no second sidebar registration/unregistration.
    text = text[:start] + "    # Termic Hub mounts the native custom element itself.\n" + text[stop:]
    start = text.index("@callback\ndef async_remove")
    text = text[:start] + '@callback\ndef async_remove(hass):\n    """No separate sidebar panel to remove."""\n    return None\n'
    path.write_text(text)
    path = TARGET / "frontend/panel.js"
    text = path.read_text()
    text = replace(text, "irpat_efficiency/", "hyundai_controller_thermelyvo/")
    text = replace(text, '"irpat-efficiency-panel"', '"termic-hub-thermelyvo-panel"')
    path.write_text(text)
    # Keep the upstream manifest for the embedded version displayed by panel.py;
    # HA does not register nested directories as independent integrations.
    (TARGET / "UPSTREAM.md").write_text(
        "# ThermelYVO embedded source\n\n"
        "Source: https://github.com/mirel2505/irpat-efficiency/tree/" + PIN +
        "\n\nGPL-3.0; original license included. Termic Hub adapts only the entry facade, "
        "runtime/API namespace, static path and custom-element identity.\n")
    print("Bundled", len(list(TARGET.rglob("*.py"))), "Python files, pinned", PIN)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("upstream")
    build(parser.parse_args().upstream)
