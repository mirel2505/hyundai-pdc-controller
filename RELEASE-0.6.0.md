# Termic Hub v0.6.0

AHS Control becomes Termic Hub, preserving the existing integration domain, entity IDs, config entry, service and heating-source controls. Native ThermelYVO tab with a unified petrol-blue/gold AHS visual theme. Includes the complete pinned ThermelYVO RC5 engine, all production native configuration forms and graphical advanced options, local history and advisory-only analysis.

## Update
1. Create a full Home Assistant backup before installing through Marketplace. Update the existing integration; do not remove AHS Control.
2. Restart Home Assistant and open Termic Hub. Verify Hyundai/Ariston controls; open ThermelYVO. Existing ThermelYVO RC5 can still operate separately during this verification.
3. For permanent integration, disable (do not delete) the separate ThermelYVO entry, then open the tab and explicitly confirm copying configuration/history. The eleven storage types are verified and originals retained. Verify historical values, topology, profiles, journals and controls before removing the old integration. Do not initialize a fresh installation if existing history must be preserved.
4. If migration fails, preserve originals and backup; use retry only after reviewing the status. The actual installation has not been migrated in CI.

## Distribution
The release tag contains the fully materialized offline engine (not just the generator). GPL-3.0-only with original ThermelYVO licensing/attribution. No runtime source downloads. Published only after candidate and real HA Core CI succeed. Previous stable release v0.5.17 remains available for rollback; restoring a complete HA backup is the safest rollback after migration. No autonomous hardware commands from ThermelYVO.
