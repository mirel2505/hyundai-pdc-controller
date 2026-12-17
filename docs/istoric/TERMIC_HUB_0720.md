# Termic Hub 0.7.20 — targeted corrections
User authorizes incremental publication only after passing Candidate and HA Core. No Modbus/ESPHome changes or live writes. 
- Correct informational grid and auxiliary power/energy identities that could reset thermal learning. Device ID rotation remains for informational history, while thermal identity uses physical mappings, associations and controller bindings (not permissions). Real flow/thermal changes still create a new epoch.
- Backward compatibility: exact 0.7.19 projection proof only; preserve existing room window and hourly report epoch identifier, migrate matching daily hash labels, rebase audit field digests on successful save, retain all stored reports. Unknown prior hash is not recertified. Unaffected configurations keep their fingerprint.
- Native diagnostics subscribe only to mapped supply/return/flow availability changes. Coalesce into one snapshot after five seconds, retain five-minute fallback, cancel listeners/timer on removal or changed mapping. No extra physical polling and no refresh on ordinary numeric changes.
- Tests: auxiliary electrical identity, true hydraulic mapping change, exact and unproven migration, hourly epoch continuity and event coalescing/cleanup. Do not claim physical validation before installation. 

Release candidate: development commit 235cfaa8293116d5cd1500f0b7749f9cbbdd7267, CI 48480503802. The versioned release workflow will repeat all checks before publication.
