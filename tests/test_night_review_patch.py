import importlib
from pathlib import Path
import sys
import tempfile
import unittest
from tools.night_review_patch import apply, edit
from tools.night_cycle import MAX_SECONDS, RETENTION_GRACE_SECONDS, SLOT


class NightReviewPatchTest(unittest.TestCase):
    def test_patch_preserves_bounded_raw_history_and_report_fields(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            package = root / "fixture_engine"
            package.mkdir()
            (package / "__init__.py").touch()
            (package / "history.py").write_text(
                "RETENTION_DAYS = 8\n\n"
                "def prune(data, slot):\n"
                "    cutoff = slot - RETENTION_DAYS * 86400\n"
                "    return {k: v for k, v in data.items() if int(k) >= cutoff}\n")
            (package / "intelligence_monitor.py").write_text(
                "def sample():\n"
                "    if True:\n"
                "        if True:\n"
                "            report=make_report(self.topology,self.epoch,self.start,self.pending,journal.entries,advice,\n"
                "                               configuration_changed=self.changed)\n")
            (package / "intelligence.py").write_text(
                'def fields(a):\n    return {k:a[k] for k in ("primary_review","observation_gaps") if k in a}\n')
            apply(package)
            for file in package.glob("*.py"):
                compile(file.read_text(), str(file), "exec")
            sys.path.insert(0, directory)
            try:
                history = importlib.import_module("fixture_engine.history")
                intelligence = importlib.import_module("fixture_engine.intelligence")
                now = 2 * MAX_SECONDS
                first = now - MAX_SECONDS - RETENTION_GRACE_SECONDS
                self.assertEqual(history.RETENTION_DAYS, 14)
                self.assertEqual(history.prune({str(first - SLOT): 1, str(first): 2}, now), {str(first): 2})
                self.assertEqual(intelligence.fields({"night_cycle": {"hours": 336}, "night_review": {"shadow": True}}),
                                 {"night_cycle": {"hours": 336}, "night_review": {"shadow": True}})
            finally:
                sys.path.remove(directory)
                for name in list(sys.modules):
                    if name == "fixture_engine" or name.startswith("fixture_engine."):
                        del sys.modules[name]

    def test_patch_rejects_missing_or_ambiguous_anchor(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "test.py"
            for content in ("absent", "old old"):
                path.write_text(content)
                with self.assertRaises(ValueError):
                    edit(path.parent, path.name, [("old", "new")])
                self.assertEqual(path.read_text(), content)


if __name__ == "__main__":
    unittest.main()
