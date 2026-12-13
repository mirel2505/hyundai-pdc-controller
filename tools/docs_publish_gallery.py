"""Publish an allow-listed screenshot gallery only after successful browser validation."""
from pathlib import Path
import re, shutil, sys, struct

tag=sys.argv[1]
if not re.fullmatch(r"v\d+\.\d+\.\d+",tag):
    raise SystemExit("Invalid release tag")
source=Path(sys.argv[2])
root=Path("docs/screenshots")
pairs=[
    ("Surse de căldură / Heating sources","homeheat-mobile.png","Setări / Settings","homeheat-settings.png"),
    ("Termoreglare / Thermal regulation","termic-hub-embedded.png","Configurare / Configuration","termic-hub-configuration.png"),
    ("Recomandări la debitmetre / Circuit advice","termic-hub-circuit-advice.png","Avertismente locale / Local warnings","termic-hub-sensor-warnings.png"),
    ("Sesiune de reglaj / Adjustment session","termic-hub-adjustment-session.png","Citiri finale / Final readings","termic-hub-final-readings.png"),
    ("Analiza surselor / Source analysis","homeheat-learning-user.png","Expert","homeheat-learning.png"),
]
files=[f for _,a,_,b in pairs for f in (a,b)]
for name in files:
    data=(source/name).read_bytes()
    if not data.startswith(b"\x89PNG\r\n\x1a\n") or len(data)<1024:
        raise SystemExit("Invalid PNG: "+name)
    width,height=struct.unpack(">II",data[16:24])
    if not (100<=width<=3000 and 80<=height<=10000):
        raise SystemExit("Invalid image dimensions: "+name)
root.mkdir(parents=True,exist_ok=True)
for name in files:
    shutil.copyfile(source/name,root/name)
body=[f"**Capturi din / Captured from {tag}** · [Release](https://github.com/mirel2505/hyundai-pdc-controller/releases/tag/{tag})", "", "<table>"]
for a,fa,b,fb in pairs:
    body.extend([f"<tr><th>{a}</th><th>{b}</th></tr>",
        f'<tr><td><img src="docs/screenshots/{fa}" width="360" alt="{a}"></td><td><img src="docs/screenshots/{fb}" width="360" alt="{b}"></td></tr>'])
body.append("</table>")
p=Path("README.md");s=p.read_text()
start="<!-- SCREENSHOT_GALLERY_START -->";end="<!-- SCREENSHOT_GALLERY_END -->"
if s.count(start)!=1 or s.count(end)!=1:raise SystemExit("Gallery markers missing")
before,rest=s.split(start);_,after=rest.split(end)
p.write_text(before+start+"\n"+"\n".join(body)+"\n"+end+after)
(root/"version.txt").write_text(tag+"\n")
