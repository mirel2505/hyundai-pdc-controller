"""0.7.20: preserve thermal learning on accounting-only auxiliary edits."""
def apply(target):
    edits={
        "history_store.py":[
            ("from .thermal_scope import fingerprint as thermal_fingerprint, legacy_fingerprint",
             "from .thermal_scope import fingerprint as thermal_fingerprint, legacy_fingerprint, v0719_fingerprint"),
            ("        self.configuration_audit = {}", "        self.configuration_audit = {}\n        self.configuration_epoch_hash = None"),
            ('            self.configuration_audit = stored.get("configuration_audit", {})',
             '            self.configuration_audit = stored.get("configuration_audit", {})\n            self.configuration_epoch_hash = stored.get("configuration_epoch_hash") or self.configuration_hash'),
            ("            if self.configuration_hash==legacy_fingerprint(topology):",
             "            if self.configuration_hash in (legacy_fingerprint(topology),v0719_fingerprint(topology)) and self.configuration_hash!=self.fingerprint(topology):"),
            ('                self.configuration_hash=self.fingerprint(topology)\n                for days',
             '                self.configuration_hash=self.fingerprint(topology)\n                # Preserve the report epoch and its original timestamp only with\n                # exact proof. Rebase field digests at next successful sample.\n                if isinstance(self.configuration_audit,dict):\n                    self.configuration_audit={**self.configuration_audit,"thermal_hash":None}\n                for days'),
            ("stamp, values, archive=self.daily_archive, configuration_audit=audit)",
             "stamp, values, archive=self.daily_archive, configuration_audit=audit, epoch_hash=self.configuration_epoch_hash)"),
            ('                self.configuration_audit = saved["configuration_audit"]',
             '                self.configuration_audit = saved["configuration_audit"]\n                self.configuration_epoch_hash = saved["configuration_epoch_hash"]'),
            ('f"{fingerprint}:{self.configuration_since}"',
             'f"{self.configuration_epoch_hash or fingerprint}:{self.configuration_since}"'),
        ],
        "history_persistence.py":[
            ("*, archive=None, configuration_audit=None):","*, archive=None, configuration_audit=None, epoch_hash=None):"),
            ("    if saved_hash != current_hash or not valid_timestamp(since):\n        since = timestamp",
             "    if saved_hash != current_hash or not valid_timestamp(since):\n        since = timestamp\n        epoch_hash = current_hash"),
            ("              'configuration_since': since}", "              'configuration_since': since,\n              'configuration_epoch_hash': epoch_hash if isinstance(epoch_hash,str) and epoch_hash else current_hash}"),
        ],
        "panel.py":[
            ('f"{history.configuration_hash}:{history.configuration_since}"',
             'f"{getattr(history,\'configuration_epoch_hash\',None) or history.configuration_hash}:{history.configuration_since}"'),
        ],
    }
    for filename,replacements in edits.items():
        path=target/filename
        text=path.read_text()
        for before,after in replacements:
            if text.count(before)!=1:
                raise RuntimeError(f"0.7.20 anchor mismatch: {filename}: {before[:80]}")
            text=text.replace(before,after,1)
        path.write_text(text)
