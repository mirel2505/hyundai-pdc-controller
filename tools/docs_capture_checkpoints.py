"""Add screenshot checkpoints to the released browser fixture, never to production code."""
from pathlib import Path
import sys

root=Path(sys.argv[1])
p=root/"tests/termic-hub-browser.cjs"
s=p.read_text()
checkpoints={
    '    await flow.getByText("Reglaje fizice în desfășurare",{exact:true}).waitFor();':
        '    await flow.screenshot({path:"termic-hub-adjustment-session.png",animations:"disabled"});',
    '    await readings.nth(1).fill("0.8");':
        '    await flow.screenshot({path:"termic-hub-final-readings.png",animations:"disabled"});',
    '    await gate.getByText(/Avertisment, analiza continuă/).waitFor();':
        '    await gate.screenshot({path:"termic-hub-sensor-warnings.png",animations:"disabled"});',
    '    assert.equal(await advice.filter({hasText:"Citire confirmată de tine"}).count(),1);':
        '    await child.locator(".loops").screenshot({path:"termic-hub-circuit-advice.png",animations:"disabled"});',
}
for anchor, shot in checkpoints.items():
    if s.count(anchor)!=1:
        raise SystemExit(f"Screenshot fixture changed; update checkpoint: {anchor}")
    s=s.replace(anchor,anchor+"\n"+shot,1)
p.write_text(s)
