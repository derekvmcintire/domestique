import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

CLI = Path(__file__).resolve().parents[1] / "plugin/domestique.py"


class SavedAttempts(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.guide = "docs/layout.md"
        self.target = {"desktop_columns": 3, "mobile_columns": 1}
        self.control, self.candidate = [], []
        for group, rows, columns in (("control", self.control, 1), ("guided", self.candidate, 3)):
            for i in range(3):
                rows.append({"ticket": "UI-01", "id": f"{group}-{i}", "revision": f"snapshot-{group}-{i}",
                             "source": "viewport probe", "base_revision": "same-base", "criteria": "same ticket",
                             "fixture": "wide and narrow", "checks": ["functional check"], "effective_model": "M",
                             "effective_effort": "medium", "tools": ["renderer"],
                             "configured_guidance": [self.guide], "supplied_guidance": [self.guide] if columns == 3 else [],
                             "target": self.target, "observed": {"desktop_columns": columns, "mobile_columns": 1},
                             "functional_check": True})

    def invoke(self, control, candidate):
        for name, contents in (("a.json", control), ("b.json", candidate)):
            (self.directory / name).write_text(json.dumps(contents))
        def files():
            return {p.name: p.read_bytes() for p in self.directory.iterdir()}
        before = files()
        command = [sys.executable, "-B", str(CLI), "compare-attempts", "--control", "a.json", "--candidate", "b.json"]
        result = subprocess.run(command, cwd=self.directory, capture_output=True, text=True, check=False,
                                env={**os.environ, "PATH": ""})
        self.assertEqual(files(), before)
        return result

    def compare(self):
        result = self.invoke({"schema": 1, "attempts": self.control}, {"schema": 1, "attempts": self.candidate})
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_six_passing_checks_with_declared_open_missing_and_confounded_inputs(self):
        report = self.compare()
        ticket = report["tickets"]["UI-01"]
        self.assertEqual((ticket["control"]["target"]["met"], ticket["candidate"]["target"]["met"]), (0, 3))
        for group in ("control", "candidate"):
            self.assertEqual(ticket[group]["attempts"], 3)
            self.assertTrue(ticket[group]["consistent_observations"])
            for evidence in ticket[group]["evidence"]:
                self.assertTrue(evidence["functional_check"])
                self.assertIsNone(evidence["human_acceptance"])
                self.assertIsNone(evidence["active_review_minutes"])
                self.assertIn("#/attempts/", evidence["record"])
        self.assertEqual(set(ticket["differences"]), {"supplied_guidance"})
        self.assertIn(self.guide, report["recommendation"]["change"])

        for row in self.control + self.candidate:
            row["target"] = "open"
        report = self.compare()
        self.assertIsNone(report["recommendation"])
        ticket = report["tickets"]["UI-01"]
        self.assertEqual(ticket["control"]["target"]["open"], 3)
        self.assertEqual(ticket["candidate"]["observations"], [{"value": self.target, "count": 3}])
        for row in self.control + self.candidate:
            row["target"] = self.target
        del self.candidate[0]["supplied_guidance"]
        report = self.compare()
        self.assertIsNone(report["recommendation"])
        self.assertIn("supplied_guidance", report["tickets"]["UI-01"]["missing"])
        self.candidate[0]["supplied_guidance"] = [self.guide]
        self.candidate[0]["effective_model"] = "M2"
        report = self.compare()
        self.assertIsNone(report["recommendation"])
        self.assertIn("effective_model", report["tickets"]["UI-01"]["interpretation"])
        self.assertEqual(report["tickets"]["UI-01"]["candidate"]["target"]["met"], 3)

    def test_missing_outcomes_and_batch_metrics_keep_their_scope(self):
        self.control[0]["observed"].pop("mobile_columns")
        self.control[0]["observed"]["desktop_columns"] = 3
        summary = {"outcomes": [{"key": "OTHER-01", "run": "run-1", "sha": "saved",
                                 "results": [{"command": ["check"], "returncode": 0}]}],
                   "scorecard": {"clarification_waits": 4, "verification_retries": 2}}
        result = self.invoke({"schema": 1, "attempts": self.control}, summary)
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertFalse(report["tickets"]["UI-01"]["matched"])
        self.assertEqual(report["tickets"]["UI-01"]["control"]["target"]["unknown"], 1)
        self.assertEqual(report["scorecards"]["candidate"][0]["clarification_waits"], 4)
        other = report["tickets"]["OTHER-01"]["candidate"]
        self.assertIsNone(other["clarifications"]["total"])
        self.assertIsNone(other["evidence"][0]["human_acceptance"])
        self.assertIsNone(report["recommendation"])

    def test_saved_outcome_distinguishes_failed_checks_from_unavailable_checks(self):
        passed = {"command": ["first-check"], "returncode": 0}
        failed = {"command": ["second-check"], "returncode": 2}
        unavailable = {"command": ["second-check"], "returncode": None}
        attempts = {"outcomes": [
            {"key": "UI-01", "run": "failed", "phase": "skipped",
             "verification_passed": False, "results": [passed, failed]},
            {"key": "UI-01", "run": "unavailable", "phase": "skipped",
             "verification_passed": False, "results": [passed, unavailable]},
            {"key": "UI-01", "run": "interrupted", "phase": "skipped"},
            {"key": "UI-01", "run": "legacy-skip", "phase": "skipped", "results": [passed]},
            {"key": "UI-01", "run": "legacy-pass", "phase": "local", "results": [passed]},
            {"key": "UI-01", "run": "passed", "phase": "local",
             "verification_passed": True, "results": [passed]},
        ]}
        result = self.invoke({"outcomes": []}, attempts)
        self.assertEqual(result.returncode, 0, result.stderr)
        evidence = json.loads(result.stdout)["tickets"]["UI-01"]["candidate"]["evidence"]
        checks = {row["id"]: row["functional_check"] for row in evidence}
        self.assertEqual(checks, {"failed": False, "unavailable": None, "interrupted": None,
                                  "legacy-skip": None, "legacy-pass": True, "passed": True})

    def test_repeated_topic_and_duplicate_attempt_identity(self):
        for row in self.candidate:
            row["supplied_guidance"] = []
            row["rework"] = {"count": 2, "topics": ["fixture reset"]}
        report = self.compare()
        self.assertEqual(report["tickets"]["UI-01"]["candidate"]["rework"]["total"], 6)
        self.assertIn("fixture reset", report["recommendation"]["change"])
        self.candidate[0]["id"] = self.control[0]["id"]
        result = self.invoke({"schema": 1, "attempts": self.control}, {"schema": 1, "attempts": self.candidate})
        self.assertEqual(result.returncode, 2)
        self.assertIn("Repeated ticket/attempt", result.stderr)
