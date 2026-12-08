"""Explicit hybrid cost scenarios; no control or inferred switching temperature."""
from .fuel_economics import finite, factor

FIELDS = {"electric_tariff", "currency", "cop", "fuel_tariff", "fuel_unit",
          "fuel_kwh_per_unit", "basis", "efficiency_percent", "auxiliary_kwh_per_heat_kwh"}


def candidate_pairs(topology):
    return [{"heat_pump_id": hp["id"], "fuel_source_id": boiler["id"],
             "zone_ids": sorted(set(hp.get("zone_ids", [])) & set(boiler.get("zone_ids", [])))}
            for hp in topology["sources"] if hp["source_type"] == "heat_pump"
            for boiler in topology["sources"] if boiler["source_type"] == "gas"
            and set(hp.get("zone_ids", [])) & set(boiler.get("zone_ids", []))]


def scenario(topology, hp_id, fuel_id, fields):
    pair = next((p for p in candidate_pairs(topology)
                 if p["heat_pump_id"] == hp_id and p["fuel_source_id"] == fuel_id), None)
    if pair is None:
        raise ValueError("invalid_hybrid_pair")
    if set(fields) != FIELDS:
        raise ValueError("incomplete_scenario")
    e, cop, tariff = (fields[k] for k in ("electric_tariff", "cop", "fuel_tariff"))
    aux, eta = fields["auxiliary_kwh_per_heat_kwh"], fields["efficiency_percent"]
    basis, unit, currency = fields["basis"], fields["fuel_unit"], fields["currency"]
    if (currency not in ("RON", "EUR") or basis not in ("HHV", "LHV")
            or unit not in ("kWh", "m3", "L", "kg") or not finite(e, 0, 100000)
            or not finite(tariff, 0, 1000000) or not finite(cop, .1, 20)
            or not finite(eta, .1, 120 if basis == "LHV" else 100)
            or not finite(aux, 0, 10)):
        raise ValueError("invalid_scenario")
    f = factor(unit, fields["fuel_kwh_per_unit"])
    hp_cost = e / cop
    fuel_only = tariff / (f * eta / 100)
    aux_cost = e * aux
    boiler_cost = fuel_only + aux_cost
    delta = boiler_cost-hp_cost
    # Compare only the exact declared scenario, not installed performance.
    return {**pair, "currency": currency, "hp_per_kwh_heat":hp_cost,
            "fuel_per_kwh_heat":boiler_cost, "fuel_only_per_kwh_heat":fuel_only,
            "auxiliary_per_kwh_heat":aux_cost,
            "break_even_cop":e/boiler_cost if e>0 and boiler_cost>0 else None,
            "difference_per_kwh_heat":abs(delta),
            "lower_cost":"equal" if abs(delta)<1e-9 else "heat_pump" if delta>0 else "fuel",
            "basis":"declared_scenario", "advisory_only":True}


def observed_hp_cost(source, period):
    """Use matched heating subset only; never compare it as full-period COP."""
    m = period.get("modes", {}).get("heating", {})
    q, e, coverage = m.get("thermal_kwh"), m.get("electric_kwh"), m.get("coverage")
    tariff, currency = source.get("tariff"), source.get("currency")
    if (period.get("status") == "shared_meter" or not finite(q, 1e-9)
            or not finite(e, 1e-9) or not finite(coverage, 1e-9, 1)):
        return None
    return {"cop":q/e, "thermal_kwh":q, "electric_kwh":e,
            "coverage":coverage, "cost_per_kwh_heat":tariff*e/q
            if finite(tariff,0,100000) and currency in ("RON","EUR") else None,
            "currency":currency if currency in ("RON","EUR") else None,
            "basis":"matched_heating_subset_current_tariff"}


def observed_overview(topology, energy):
    return {s["id"]: {key: result for key, row in energy.get(s["id"], {}).items()
                      if (result := observed_hp_cost(s, row)) is not None}
            for s in topology["sources"] if s["source_type"] == "heat_pump"}
