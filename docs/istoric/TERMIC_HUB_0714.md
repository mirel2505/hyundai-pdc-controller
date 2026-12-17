# Termic Hub 0.7.14
- 48-hour hydraulic reassessment starts at the first whole five-minute slot after both the latest physical baseline/intervention and current thermal configuration. No change to thermal identity, history or journal.
- Progress counts aligned, valid indoor reference and outdoor slots; total 576 for a full 48h, and separate coverage of elapsed slots. The 24h curve gate is unchanged and remains independent.
- Show hydraulic report age and skew for supply-return pair and supply-return-flow triplet. Keep 900s age and 300s skew limits for live calculations; do not fake synchronized values. Other algorithm-specific stricter limits unchanged.
- Validate installed runtime and actual telemetry after update. No device controls modified.
