import json
import re
import unittest
from pathlib import Path


class Packaging(unittest.TestCase):
    def test_checks_run_for_pull_requests_and_main_pushes(self):
        workflow = Path(__file__).resolve().parents[1] / ".github/workflows/checks.yml"
        # Check the event declarations without adding a YAML dependency to the test suite.
        events = re.search(r"^on:\s*\n((?: +[^\n]+\n)+)", workflow.read_text(), re.MULTILINE)
        self.assertIsNotNone(events, "Expected the Checks workflow to declare its event filters")
        entries = re.split(r"\n(?=  \S)", events[1].rstrip())
        self.assertCountEqual(entries, ["  pull_request:", "  push:\n    branches: [main]"])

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
            for name in ("start-work", "setup-workflow", "workflow-doctor", "review-work", "project-brief",
                         "work-breakdown", "organize-backlog", "fix-conflicts"):
                skill = base / "skills" / name / "SKILL.md"
                self.assertIn(f"name: {name}\n", skill.read_text())
                self.assertTrue((skill.parent / "../../domestique.py").is_file())

            brief = base / "skills/project-brief/SKILL.md"
            for resource in ("../../templates/requirements.md", "references/examples.md",
                             "references/interview-regression.md"):
                self.assertIn(f"]({resource})", brief.read_text())
                self.assertTrue((brief.parent / resource).is_file())
            breakdown = base / "skills/work-breakdown/SKILL.md"
            for resource in ("../../templates/issue.md", "../../templates/backlog.md", "references/examples.md"):
                self.assertIn(f"]({resource})", breakdown.read_text())
                self.assertTrue((breakdown.parent / resource).is_file())
            self.assertIn("](../work-breakdown/SKILL.md)", brief.read_text())

            doctor = base / "skills/workflow-doctor/SKILL.md"
            for resource in ("../setup-workflow/references/project-guidance.md", "references/guidance-examples.md"):
                self.assertIn(f"]({resource})", doctor.read_text())
                self.assertTrue((doctor.parent / resource).is_file())
    def test_organize_backlog_resources_ship_in_both_marketplaces(self):
        root = Path(__file__).resolve().parents[1]
        for folder in (".claude-plugin", ".agents/plugins"):
            entry = json.loads((root / folder / "marketplace.json").read_text())["plugins"][0]
            source = entry["source"]
            base = root / (source if isinstance(source, str) else source["path"])
            skill = base / "skills/organize-backlog/SKILL.md"
            # Installed relative links must remain within the shipped plugin and resolve.
            resources = re.findall(r"\]\(([^)]+\.md)\)", skill.read_text())
            self.assertCountEqual(resources, ["references/trackers.md", "references/exercises.md"])
            for resource in resources:
                target = (skill.parent / resource).resolve()
                self.assertIn(base.resolve(), target.parents)
                self.assertTrue(target.is_file(), resource)

    def test_start_work_references_ship_with_the_skill(self):
        skill = Path(__file__).resolve().parents[1] / "plugin/skills/start-work"
        entry = (skill / "SKILL.md").read_text()
        for reference in ("pasted-tasks.md", "clarification.md", "implementation-routing.md", "ticket-loop.md"):
            resource = "references/" + reference
            self.assertIn(f"]({resource})", entry)
            self.assertTrue((skill / resource).is_file())
        self.assertIn("](references/ticket-context.md)", entry)
        self.assertTrue((skill / "references/ticket-context.md").is_file())
        for workflow in ("implementation-routing.md", "ticket-loop.md"):
            self.assertIn("](delegated-review.md)", (skill / "references" / workflow).read_text())
        review = skill / "references/delegated-review.md"
        review_skill = "../../review-work/SKILL.md"
        self.assertIn(f"]({review_skill})", review.read_text())
        self.assertTrue((review.parent / review_skill).is_file())
