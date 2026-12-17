"""Collect observed night operating context and close the legacy flow-trial path."""
import json
from pathlib import Path
from shutil import copy2
from night_review_patch import edit


def apply(target):
    copy2(Path(__file__).with_name("night_operation.py"), target / "night_operation.py")
    changes = json.loads("{\"history_store.py\":[[\"                values.update(source_samples(topology,modes,telemetry,stamp))\",\"                values.update(source_samples(topology,modes,telemetry,stamp))\\n                from .night_operation import mode_samples, read_native\\n                values.update(mode_samples(topology,modes,telemetry,read_native(self.hass,topology),stamp))\"]],\"panel.py\":[[\"            topology, recommendations(topology, history.data, now, journal.entries,\\n                                      history.configuration_since, journal.reviews,valve_positions=journal.valve_positions),\",\"            topology, history.advice(topology, journal.entries, journal.reviews, valve_positions=journal.valve_positions),\"]],\"flow_trial.py\":[[\"            or row.get(\\\"advice_basis\\\") == \\\"adaptive_relative\\\"\",\"            or row.get(\\\"advice_basis\\\") in (\\\"adaptive_relative\\\", \\\"night_relative\\\")\"]],\"frontend/panel.js\":[[\"    box.append(this.node(\\\"p\\\",status,\\\"muted\\\"));\\n    const fmt=v=>Number.isFinite(v)?v.toFixed(2)+\\\"°C\\\":\\\"—\\\";\\n    const saved=a.night_previous;\",\"    box.append(this.node(\\\"p\\\",status,\\\"muted\\\"));\\n    const nights=n.nights||[];\\n    if(nights.length){\\n      const counts=[[\\\"temperature_coverage\\\",this.t(\\\"Nopți cu temperaturi lipsă\\\",\\\"Nights with missing temperatures\\\")],[\\\"operating_evidence_missing\\\",this.t(\\\"Nopți cu regim neconfirmat\\\",\\\"Nights with unconfirmed operation\\\")],[\\\"conflicting_operation\\\",this.t(\\\"Nopți cu alt regim/sursă\\\",\\\"Nights with other operation/source\\\")]];\\n      for(const [code,label] of counts){const count=nights.filter(x=>x.reason===code).length;if(count)box.append(this.node(\\\"small\\\",label+\\\": \\\"+count,\\\"muted\\\"));}\\n    }\\n    const fmt=v=>Number.isFinite(v)?v.toFixed(2)+\\\"°C\\\":\\\"—\\\";\\n    const saved=a.night_previous;\"]]}")
    for filename, replacements in changes.items():
        edit(target, filename, replacements)
