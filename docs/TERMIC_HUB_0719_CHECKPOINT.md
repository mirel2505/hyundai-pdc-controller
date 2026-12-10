# Termic Hub 0.7.19 — development checkpoint 1

Development only; do not create a release branch or publish before the consolidated lot and green CI. Installed release remains 0.7.18. No live HA changes.

## Source reporting investigation
- The live bridge exposes an ESPHome version sensor; firmware version confirmed as 2026.10.1 on 10 December 2026. Firmware YAML is not in the authorized Bridge YAML list. Actual poll schedule, register groups, scan duration, timeout/retry rates and publication filters cannot be confirmed from HA state history. No private identifiers, readings, config hashes or installation data are included here.
- 3DStar publishes an example with a 10 s update interval: https://3dstar.ro/integrare_pompa_de_caldura_prin_modbus_in_home_assistant . It is not proof of the installed configuration. ESPHome 2026.9+ changed Modbus scheduling: https://esphome.io/blog/2026/09/16/esphome-2026-9/ ; https://esphome.io/components/sensor/modbus_controller/ ; https://esphome.io/components/sensor/ . Need authorized actual firmware source and successful response instrumentation before tuning physical polling; do not flash firmware, change baud/registers or introduce another Modbus master. Proposed 5–10 s dynamic/30 s outdoor/60–120 s static remains a test target, not a measured result.
- Distinguish hardware response, ESPHome publication, HA last_reported, HA last_updated and state-change history. No synthetic heartbeat or cached-state refresh establishes physical freshness.

## First development change
Universal source telemetry and Midea diagnostic values update in place on HA state changes, rather than rebuilding the source card tree whenever a measured value changes. Structural changes, catalog presence and activity still invalidate the structural key. Timestamps on live value tooltips are HA report/update timestamps, explicitly not proof of a new Modbus read. No faster WebSocket polling, new service calls, sampling changes or history/config changes. Existing 30 s inventory refresh remains separate. Browser regression covers live value updates, node identity, unavailable state and timestamp explanation.

## Remaining
CI pending; no claim of test success or measured UI performance. Physical firmware tuning remains conditional on authorized source access. Continue all stages in CHAT_HANDOFF_2026-12-10.md, including thermal identity/history, snapshot diagnostics, data gaps, mode/defrost evidence, recommendations and UI, before final 0.7.19 release.
