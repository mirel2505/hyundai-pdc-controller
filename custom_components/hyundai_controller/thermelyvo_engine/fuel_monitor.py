"""Separate fuel ledger using the proven cumulative-meter interval engine."""
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .storage_identity import storage_key
from .energy_store import EnergyStore
from .fuel_economics import UNIT_ALIASES, finite, fuel_cost
from .accounting_meter import raw_sample


class FuelMonitor:
    def __init__(self, hass, entry):
        self.hass = hass
        self.history = EnergyStore(Store(hass, 1, storage_key(entry, "fuel"), atomic_writes=True))

    def samples(self, topology, now):
        """A selected counter must be cumulative and have the declared unit."""
        electric = {b["entity_id"] for b in topology.get("telemetry", [])
                    if b["group"] == "sources" and b["role"] == "electrical_energy"}
        result = {}
        for source in topology["sources"]:
            f = source.get("fuel", {})
            raw = source.get("raw_fuel_meter")
            if raw and not f.get("meter_entity"):
                sample = raw_sample(self.hass.states.get(raw["entity_id"]), raw, now)
                sample["blocked"] = raw["entity_id"] in electric
                result[source["id"]] = sample
                continue
            eid = f.get("meter_entity")
            if not eid:
                continue
            state = self.hass.states.get(eid)
            status, value, stamp = "unavailable", None, None
            if state is not None:
                attributes = state.attributes
                unit = UNIT_ALIASES.get(attributes.get("unit_of_measurement"))
                reported = getattr(state, "last_reported", None) or state.last_updated
                stamp = reported.timestamp()
                try:
                    raw = float(state.state)
                except (TypeError, ValueError, OverflowError):
                    raw = None
                if (unit == f.get("meter_unit") and attributes.get("state_class") in ("total", "total_increasing")
                        and finite(raw) and finite(f.get("meter_kwh_per_unit"), 1e-6)
                        and 0 <= now-stamp <= 60):
                    value = raw*f["meter_kwh_per_unit"]
                    status = "reported" if finite(value) else "unavailable"
            result[source["id"]] = {"entity_id": eid, "status": status, "value": value, "timestamp": stamp,
                "blocked": eid in electric, "signature_extra": [f["kind"], f["basis"], f["meter_unit"], f["meter_kwh_per_unit"]]}
        return result

    def overview(self, topology, now, tz, *, dates=None):
        samples = self.samples(topology, now)
        try:
            result = self.history.overview(samples, now, tz, dates=dates)
        except ValueError:
            return {}
        for source in topology["sources"]:
            f = source.get("fuel", {})
            for row in result.get(source["id"], {}).values():
                # EnergyStore's generic counter internals retain legacy names;
                # only this separate fuel ledger uses them for input energy.
                value = row.pop("electric_kwh")
                raw = source.get("raw_fuel_meter") if not f.get("meter_entity") else None
                row["fuel_kwh"] = None if raw else value
                if raw:
                    reported = row.get("reported_deltas", {})
                    row.update(raw_quantity=reported.get("quantity"), raw_unit=raw["unit"], raw_kind=raw["kind"],
                               raw_report_count=reported.get("report_count", 0),
                               raw_cross_date_count=reported.get("cross_date_count", 0))
                    row["coverage"] = None
                    if row["status"] != "shared_meter":
                        row["status"] = "report_deltas" if reported.get("report_count") else "insufficient_data"
                row.pop("modes", None)
                row.pop("estimated_cost", None)
                row["energy_basis"] = f.get("basis")
                row["current_tariff_cost"] = None if raw else fuel_cost(row["fuel_kwh"], f)
        return result

    def export(self):
        """Translate the counter ledger into explicitly fuel-labeled records."""
        rows = []
        for sid, segments in self.history.data.items():
            for i, seg in enumerate(segments):
                signature = seg["signature"]
                for day, row in sorted(seg.get("reported_deltas", {}).get("days", {}).items()):
                    rows.append({"source_id": sid, "meter_segment": i, "meter_signature": signature,
                                 "local_date": day, "fuel_kwh": None, "raw_quantity": row["quantity"],
                                 "raw_kind": signature[3], "raw_unit": signature[4],
                                 "basis": "closing_report_date", "report_count": row["report_count"],
                                 "cross_date_count": row["cross_date_count"]})
                for day, row in sorted(seg["ledger"].get("days", {}).items()):
                    signature = seg["signature"]
                    raw = len(signature) >= 5 and signature[2] == "raw_fuel"
                    value = row["electric_kwh"] if row["electric_seconds"] else None
                    rows.append({"source_id": sid, "meter_segment": i, "meter_signature": signature,
                                 "local_date": day, "fuel_kwh": None if raw else value,
                                 **({"raw_quantity": value, "raw_kind": signature[3], "raw_unit": signature[4]} if raw else {}),
                                 "observed_seconds": row["electric_seconds"]})
        return rows
