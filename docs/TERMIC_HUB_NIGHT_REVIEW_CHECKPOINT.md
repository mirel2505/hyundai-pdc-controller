# Termic Hub — night-first development checkpoint (2026-12-17)

Branch: development/termic-hub-night-review. Base: verified v0.7.28 tag/release commit ce09bc94e82b1d8cfa7c5f923ad059d9ca7985bf. Current work commit is the commit containing this checkpoint. The older development/termic-hub handoff (v0.6.1) is superseded; development/termic-hub-universal was one commit behind the release base. No AGENTS.md found in the release tree. No edits to main, release branches, firmware, HA live or version metadata. No release authorized. No Work/Codex or manual CI dispatch.

## Requirements

Night-first advice with configurable local 18:00–08:00, day comfort reporting with lower influence, aligned area-weighted common reference (target-adjusted when targets differ), comparable weather and heating operation, repeated nights, insufficient/stale data never replaced with daytime advice. Collect automatically; first evaluation after 48 elapsed hours, then hourly cumulative through the last actual confirmed manual flow change, persist across restarts. Preserve sensor bindings, storage and all existing hydraulic protections. Consolidated delivery; no partial release.

## Done (foundation, not connected to runtime)

- Pure tools/night_balance.py calculates synchronized night evidence from supplied UTC 5-minute slots, local timezone and configurable whole hours. It counts complete nights, excludes missing data and unknown/conflicting source operation, compares weather and observed heating fraction, reports day/night difference and counts. Direction depends on consistent nocturnal residuals, not daytime solar gains.
- Provisional conservative parameters (not commissioning standards): at least two comparable complete nights, 90% aligned evidence, +/-0.5 C residual, outdoor means within 2 C, heating duty difference at most 25 percentage points, at least 10% observed heating. Day data is descriptive only in this first lot. Unknown source mode blocks night evidence. The latest missing common temperature sample blocks new directions. No physical commands.
- Six synthetic Python unittest cases executed locally: solar gain reversal, latest sample missing, missing night samples, weather/unknown operation, DST transitions, configurable hours. All pass. Local Git blob hashes: tools/night_balance.py 047c87111f2e43cfdf30fc9b0bcf860b5f6ad05f; tests/test_night_balance.py 73e6816de94fbb24d882a0ee054e6973f75222df. Verify repository blob hashes after commit. Full checkout unavailable due to DNS; full integration tests not run.

## Open

- Critical: history.py retains raw slots for only 8 days. Design persistent cycle evidence (including gaps, schedule/operation, config epoch and timezone) rather than silently using a truncated moving window. Do not recover missing older slots by inventing samples. Handle migration and manual flow reset distinctly from actual thermal topology changes. Do not persist stale directions.
- Wire module reproducibly through vendor_thermelyvo.py, runtime advice/hourly reports, and options/UI/diagnostics. Validate DST for arbitrary configured boundary hours, latest source freshness, different targets, excluded/shared sensors, incomplete nights, weather matching and prolonged cycles. The helper is deliberately not yet wired to live recommendations. Preserve hydraulic/effect/supply safety gates and verify which are advisory rather than unnecessary blocks.
- Real replay: compare the old executable algorithm vs new on the existing HA history for living day-warm/night-cold and missing data; not done. No household data in this public repo.
- Power source persistence/recovery, event-driven Modbus display audit without firmware changes, sensor quality, explicit popup errors and all other agreed consolidated fixes remain open.
- Next: storage/epoch/confirmed-adjustment semantics and integration regression tests, then UI and remaining fixes. Run targeted local tests where possible, full candidate and HA Core only at the consolidated validation point. No publication before verified.
