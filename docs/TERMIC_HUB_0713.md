# Termic Hub 0.7.13
- Native read-only diagnostic sensor reports actual journal reference counts, stored learning age and coverage, zone advice/curve gate, persistence failure, hydraulic report age and weather capability. No raw files or commands exposed. Sampling every five minutes.
- Persist exact legacy hydraulic signatures at startup, atomically; unmatched signatures are retained, not retroactively certified.
- Electrical accounting changes invalidate only electrical defrost/recovery deltas, preserving observed thermal duration and recovery when the thermal configuration is unchanged. Signed thermal confirmation is independent of electrical power pairing.
- Weather-specific predictive cache identity; report generation filters forecast identity; never reuse old provider after a source switch.
- Existing telemetry freshness policies unchanged pending hardware observation; diagnostic ages now exposed. Real restart, reference persistence and algorithm validation remain necessary.
