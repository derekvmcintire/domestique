import json
import unittest
from pathlib import Path

from tools.eval import summarize


class Packaging(unittest.TestCase):
    def test_marketplaces(self):
        root = Path(__file__).resolve().parents[1]
        for folder in [".claude-plugin", ".agents/plugins"]:
            catalog = json.loads((root / folder / "marketplace.json").read_text())
            entry = catalog["plugins"][0]
            source = entry["source"]
            base = root / (source if isinstance(source, str) else source["path"])
            for file in ["plugin.json", ".claude-plugin/plugin.json"]:
                meta = json.loads((base / file).read_text())
                self.assertEqual(entry["name"], meta["name"])
                self.assertIn('VERSION = "' + meta["version"] + '"',
                              (base / "engine/__init__.py").read_text())
            for name in ("start-work", "setup-workflow", "workflow-doctor", "review-work", "project-brief"):
                skill = base / "skills" / name / "SKILL.md"
                self.assertIn(f"name: {name}\n", skill.read_text())
                self.assertTrue((skill.parent / "../../domestique.py").is_file())

            brief = base / "skills/project-brief/SKILL.md"
            for resource in ("../../templates/requirements.md", "references/examples.md"):
                self.assertIn(f"]({resource})", brief.read_text())
                self.assertTrue((brief.parent / resource).is_file())

    def test_eval(self):
        records = [{"outcome": "first", "minutes": 5, "tokens": 100},
                   {"outcome": "abandoned", "minutes": 3}]
        result = summarize(records)
        self.assertEqual(result["minutes_per_accepted"], 8)
        self.assertIsNone(result["tokens_per_accepted"])
