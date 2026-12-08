"""User-entered consumption/purchase ledger; never merged with sensor totals."""
from datetime import date
from decimal import Decimal
from hashlib import sha256
import json
from math import isfinite
from uuid import uuid4

UNITS = {"electricity": ("kWh",), "gas": ("kWh", "m3"), "lpg": ("kWh", "m3", "L", "kg")}
CURRENCIES = ("RON", "EUR")
KINDS = ("consumption", "purchase")
MAX_RECORDS = 5000


def revision(rows):
    return sha256(json.dumps(rows, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def _date(value):
    if not isinstance(value, str):
        raise ValueError("invalid_date")
    try:
        d = date.fromisoformat(value)
    except ValueError:
        raise ValueError("invalid_date") from None
    if d.isoformat() != value:
        raise ValueError("invalid_date")
    return d


def _amount(value):
    if value is None:
        return None
    if (type(value) not in (int, float) or not isfinite(value)
            or not 0 <= value <= 1e9):
        raise ValueError("invalid_amount")
    return value


def record(fields, today, identifier=None):
    if set(fields) - {"date", "fuel", "kind", "quantity", "unit", "cost", "currency",
                      "period_start", "period_end", "note", "source_id", "source_name"}:
        raise ValueError("invalid_fields")
    day = _date(fields.get("date"))
    if day > today:
        raise ValueError("future_date")
    fuel, kind = fields.get("fuel"), fields.get("kind")
    if fuel not in UNITS or kind not in KINDS:
        raise ValueError("invalid_kind")
    qty, cost = _amount(fields.get("quantity")), _amount(fields.get("cost"))
    unit, currency = fields.get("unit"), fields.get("currency")
    if qty is None and cost is None:
        raise ValueError("amount_required")
    if (qty is None and unit is not None) or (qty is not None and unit not in UNITS[fuel]):
        raise ValueError("invalid_unit")
    if (cost is None and currency is not None) or (cost is not None and currency not in CURRENCIES):
        raise ValueError("invalid_currency")
    first, last = fields.get("period_start"), fields.get("period_end")
    if (first is None) != (last is None):
        raise ValueError("incomplete_period")
    if first is not None and (kind != "consumption" or not _date(first) <= _date(last) <= today):
        raise ValueError("invalid_period")
    note = fields.get("note", "")
    if not isinstance(note, str) or len(note) > 500:
        raise ValueError("invalid_note")
    sid, name = fields.get("source_id"), fields.get("source_name")
    if sid is not None and (not isinstance(sid, str) or not sid or not isinstance(name, str) or not name.strip()):
        raise ValueError("invalid_source")
    if sid is None and name is not None:
        raise ValueError("invalid_source")
    return {"id": identifier or uuid4().hex, "date": day.isoformat(), "fuel": fuel,
            **({"source_id": sid, "source_name": name} if sid is not None else {}),
            "kind": kind, "quantity": qty, "unit": unit, "cost": cost, "currency": currency,
            "period_start": first, "period_end": last, "note": note.strip()}


def totals(rows):
    """Totals by entry date, separate fuel, kind, unit and currency."""
    values = {}
    for r in rows:
        for field, unit in (("quantity", "unit"), ("cost", "currency")):
            if r[field] is not None:
                key = (r["fuel"], r["kind"], field, r[unit])
                values[key] = values.get(key, Decimal(0)) + Decimal(str(r[field]))
    return [{"fuel": fuel, "kind": kind, "metric": metric, "unit": unit, "value": float(value)}
            for (fuel, kind, metric, unit), value in sorted(values.items())]


def mutate(rows, *, action, expected_revision, today, fields=None, identifier=None):
    if expected_revision != revision(rows):
        raise ValueError("ledger_changed")
    def identity(r):
        # Labels can change; the source ID is the stable identity.
        return {k:v for k,v in r.items() if k not in ("id", "source_name") and v is not None}
    if action == "add":
        if len(rows) >= MAX_RECORDS or identifier is not None:
            raise ValueError("ledger_limit_or_invalid_reference")
        new = record(fields or {}, today)
        if any(identity(r) == identity(new) for r in rows):
            raise ValueError("duplicate_record")
        return [*rows, new]
    if action not in ("edit", "delete") or not any(r["id"] == identifier for r in rows):
        raise ValueError("invalid_reference")
    if action == "delete":
        return [r for r in rows if r["id"] != identifier]
    new = record(fields or {}, today, identifier)
    if any(r["id"] != identifier and identity(r) == identity(new) for r in rows):
        raise ValueError("duplicate_record")
    return [new if r["id"] == identifier else r for r in rows]
