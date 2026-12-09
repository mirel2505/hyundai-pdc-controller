# Termic Hub 0.7.16
- Explicit selected HA area IDs are mandatory for registry import. New areas start unchecked; existing linked rooms are identified and are not moved or reconfigured by reimport. The thermal algorithms consume the saved Termic Hub topology only, not the live HA area registry.
- Existing imported rooms and physical loop assignments are retained. The live 0.7.15 diagnostic shows one configured targeted room with no loop assignment; its identity was filtered by the connector. Do not silently exclude it, fabricate assignments, or relabel the physical journal.
- Room-by-room mapping diagnostics show count and positions of actual linked loops, including zero, in both UI and the native audit entity. A configuration correction requires actual confirmed physical association.
- No changes to thermal or hydraulic history identity, current physical configuration, or equipment controls.
