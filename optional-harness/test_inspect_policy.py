"""Exercise static inspection through its CLI from an isolated directory."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import gate as g


HERE = Path(__file__).resolve().parent
EXAMPLES = HERE / "examples"


class InspectPolicyTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def write_json(self, name, value, encoding="utf-8"):
        path = self.root / name
        path.write_text(json.dumps(value), encoding=encoding)
        return path

    def run_cli(self, code, *args):
        result = subprocess.run(
            [sys.executable, "-B", "-X", "utf8", str(HERE / "inspect-policy.py"), *map(str, args)],
            cwd=self.root, env=os.environ | {"PATH": ""}, capture_output=True, text=True,
            encoding="utf-8", timeout=5,
        )
        self.assertEqual(result.stderr, "")
        self.assertEqual(result.returncode, code, result.stdout)
        report = json.loads(result.stdout)
        self.assertEqual(report["inspection"], "static-policy")
        self.assertEqual(report["status"], {0: "match", 1: "mismatch", 2: "invalid-input"}[code])
        self.assertNotIn("approved", report)
        return report

    def assert_error(self, reason, source, *args):
        problem = {"reason": reason}
        if source is not None:
            problem["input"] = source
        self.assertEqual(self.run_cli(2, *args), {
            "inspection": "static-policy", "status": "invalid-input", "problems": [problem],
        })

    def test_no_answer_rule(self):
        report = self.run_cli(0, "--policy", HERE / "policy.example.json")
        self.assertEqual(report, {
            "inspection": "static-policy", "status": "match", "operation": "none",
            "decisionRule": None, "directChecks": ["test.js", "change.js"],
            "expectedAnswers": None, "checkSha256": None, "problems": [],
        })
        answers = self.write_json("unneeded.json", {})
        report = self.run_cli(1, "--policy", HERE / "policy.example.json", "--answers", answers)
        self.assertEqual(report["problems"], [{"reason": "unexpected-answers"}])

    def test_decision_rules(self):
        migrate = json.loads((EXAMPLES / "migrate.policy.json").read_bytes())
        removal = self.write_json("remove.json", migrate | {"decisionRule": "notes-remove-v1"}, "utf-8-sig")
        remove_answers = self.write_json("remove-answers.json", {"legacy": "remove", "duplicates": "keep"}, "utf-8-sig")
        cases = (
            (EXAMPLES / "migrate.policy.json", EXAMPLES / "migrate.answers.json", "migration", "notes-retain-v1",
             ["check.py", "change.py"], {"legacy": "retain", "duplicates": "keep"}),
            (removal, remove_answers, "migration", "notes-remove-v1", ["check.py", "change.py"],
             {"legacy": "remove", "duplicates": "keep"}),
            (EXAMPLES / "replace.policy.json", EXAMPLES / "replace.answers.json", "restore", "notes-replace-v1",
             ["test.js", "change.js"], {"scope": "full", "localOnlyRecords": "delete", "duplicateIdPriority": "backup"}),
        )
        for policy, answers, operation, rule, direct, expected in cases:
            with self.subTest(rule=rule):
                report = self.run_cli(0, "--policy", policy, "--answers", answers)
                fixed_code = g.RULES[rule][3]
                self.assertEqual(report, {
                    "inspection": "static-policy", "status": "match", "operation": operation,
                    "decisionRule": rule, "directChecks": direct, "expectedAnswers": expected,
                    "checkSha256": hashlib.sha256(fixed_code.encode("utf-8")).hexdigest(), "problems": [],
                })

    def test_missing_file_and_missing_items(self):
        policy = EXAMPLES / "migrate.policy.json"
        report = self.run_cli(1, "--policy", policy)
        self.assertEqual(report["problems"], [{"reason": "answers-required"}])
        empty = self.write_json("empty.json", {})
        report = self.run_cli(1, "--policy", policy, "--answers", empty)
        self.assertCountEqual(report["problems"], [
            {"reason": "missing-answer", "field": "legacy"},
            {"reason": "missing-answer", "field": "duplicates"},
        ])

    def test_reports_combined_problems_without_input_values(self):
        answers = self.write_json("synthetic-input.json", {
            "localOnlyRecords": "keep", "duplicateIdPriority": ["internal-value"],
            "internal-key": "another-value", "second-key": None,
        })
        report = self.run_cli(1, "--policy", EXAMPLES / "replace.policy.json", "--answers", answers)
        self.assertCountEqual(report["problems"], [
            {"reason": "different-answer", "field": "localOnlyRecords"},
            {"reason": "invalid-answer", "field": "duplicateIdPriority"},
            {"reason": "missing-answer", "field": "scope"},
            {"reason": "extra-answers", "count": 2},
        ])
        for secret in ("keep", "internal-value", "internal-key", "another-value", "second-key", str(answers)):
            self.assertNotIn(secret, json.dumps(report))

    def test_invalid_json_or_document_shape(self):
        policy = EXAMPLES / "migrate.policy.json"
        bad = self.root / "synthetic-bad.json"
        cases = (
            (b'{"broken":', "invalid-json"),
            (b'{"legacy":1,"legacy":2}', "duplicate-key"),
            (b'{"extra":{"case":1,"case":2}}', "duplicate-key"),
            (b'{"value":NaN}', "invalid-json"),
            (b'{"value":-Infinity}', "invalid-json"),
            (b'{"value":"\xff"}', "invalid-json"),
            (br'{"value":"\ud800"}', "invalid-json"),
            (b'{"value":' + b"[" * 10000 + b"]" * 10000 + b"}", "invalid-json"),
            (b"null", "expected-object"),
            (b"[]", "expected-object"),
        )
        for document, reason in cases:
            with self.subTest(document=document[:40]):
                bad.write_bytes(document)
                self.assert_error(reason, "answers", "--policy", policy, "--answers", bad)
                self.assert_error(reason, "policy", "--policy", bad)

    def test_invalid_and_unsupported_policy(self):
        base = json.loads((EXAMPLES / "migrate.policy.json").read_bytes())
        cases = (
            ({"tests": False}, "invalid-policy"),
            ({"decisionRule": "synthetic-unknown-rule"}, "unsupported-decision-rule"),
            ({"decisionRule": "notes-replace-v1"}, "invalid-policy"),
        )
        for patch, reason in cases:
            with self.subTest(patch=patch):
                path = self.write_json("synthetic-policy.json", base | patch)
                self.assert_error(reason, "policy", "--policy", path)

    def test_unreadable_and_oversize_files(self):
        self.assert_error("unreadable-file", "policy", "--policy", self.root / "missing.json")
        self.assert_error("not-regular-file", "policy", "--policy", self.root)
        answers = self.root / "size.json"
        policy = EXAMPLES / "migrate.policy.json"
        valid = (EXAMPLES / "migrate.answers.json").read_bytes()
        answers.write_bytes(valid.ljust(128 * 1024))
        self.run_cli(0, "--policy", policy, "--answers", answers)
        answers.write_bytes(valid.ljust(128 * 1024 + 1))
        self.assert_error("input-too-large", "answers", "--policy", policy, "--answers", answers)

    def test_nesting_limit(self):
        policy = EXAMPLES / "migrate.policy.json"
        nested = None
        for _ in range(63):
            nested = [nested]
        valid = {"legacy": "retain", "duplicates": "keep", "extra": nested}
        answers = self.write_json("nested.json", valid)
        report = self.run_cli(1, "--policy", policy, "--answers", answers)
        self.assertEqual(report["problems"], [{"reason": "extra-answers", "count": 1}])
        self.write_json("nested.json", valid | {"extra": [nested]})
        self.assert_error("invalid-json", "answers", "--policy", policy, "--answers", answers)

    @unittest.skipUnless(hasattr(os, "mkfifo"), "requires a named pipe")
    def test_rejects_fifo_without_opening_it(self):
        fifo = self.root / "not-a-file.json"
        os.mkfifo(fifo)
        self.assert_error("not-regular-file", "policy", "--policy", fifo)

    def test_rejects_unsupported_arguments_without_echoing_them(self):
        policy = HERE / "policy.example.json"
        for args in ((), ("--policy",), ("--pol", policy), ("--policy", policy, "--apply"),
                     ("--policy", policy, "--ans", "synthetic-value"), ("--policy", policy, "some-path")):
            with self.subTest(args=args):
                self.assert_error("invalid-arguments", None, *args)

    def test_rejects_repeated_file_options(self):
        migrate = EXAMPLES / "migrate.policy.json"
        answers = EXAMPLES / "migrate.answers.json"
        cases = (
            ("--policy", HERE / "policy.example.json", "--policy", migrate, "--answers", answers),
            (f"--policy={migrate}", f"--policy={migrate}", f"--answers={answers}"),
            ("--policy", migrate, "--answers", answers, "--answers", answers),
            (f"--policy={migrate}", f"--answers={answers}", f"--answers={answers}"),
        )
        for args in cases:
            with self.subTest(args=args):
                self.assert_error("invalid-arguments", None, *args)

    def test_leaves_input_and_working_directory_unchanged(self):
        base = json.loads((HERE / "policy.example.json").read_bytes())
        source = "require('node:fs').writeFileSync('contract-ran', 'unexpected');"
        policy = self.write_json("read-only.json", base | {"contract": source, "data": ["unavailable.db"]})
        original = policy.read_bytes()
        report = self.run_cli(0, "--policy", policy)
        self.assertEqual(list(self.root.iterdir()), [policy])
        self.assertEqual(policy.read_bytes(), original)
        self.assertNotIn(source, json.dumps(report))
        self.assertNotIn("unavailable.db", json.dumps(report))


if __name__ == "__main__":
    unittest.main()
