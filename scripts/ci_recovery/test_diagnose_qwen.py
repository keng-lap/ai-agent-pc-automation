"""CPU-free tests for the Qwen diagnosis contract."""
from __future__ import annotations

import unittest

from diagnose_qwen import build_prompt, extract_json_object


class DiagnosisOutputTests(unittest.TestCase):
    def setUp(self) -> None:
        self.valid = (
            '{"classification":"TEST_FAILURE",'
            '"root_cause":"ASSERTION_MISMATCH",'
            '"next_action":"INSPECT_IMPLEMENTATION_AND_ASSERTION",'
            '"confidence":"HIGH"}'
        )

    def test_accepts_exact_allowlisted_diagnosis(self) -> None:
        result = extract_json_object(self.valid)
        self.assertEqual(result["classification"], "TEST_FAILURE")
        self.assertEqual(result["root_cause"], "ASSERTION_MISMATCH")

    def test_rejects_extra_fields_and_arbitrary_values(self) -> None:
        with self.assertRaisesRegex(ValueError, "UNEXPECTED_JSON_SCHEMA"):
            extract_json_object(self.valid[:-1] + ',"patch":"print(1)"}')
        with self.assertRaisesRegex(ValueError, "UNEXPECTED_DIAGNOSIS_VALUE"):
            extract_json_object(self.valid.replace("TEST_FAILURE", "RUN_SHELL"))

    def test_rejects_invalid_or_missing_json(self) -> None:
        cases = (
            ("not json", "NO_JSON_OBJECT"),
            ('{"classification":', "INVALID_JSON"),
            ("[]", "NO_JSON_OBJECT"),
        )
        for output, reason in cases:
            with self.subTest(output=output):
                with self.assertRaisesRegex(ValueError, reason):
                    extract_json_object(output)

    def test_prompt_marks_fixture_as_untrusted_and_requests_json_only(self) -> None:
        prompt = build_prompt({"step": "synthetic failure"})
        self.assertIn("untrusted evidence", prompt)
        self.assertIn("Return JSON only", prompt)
        self.assertIn("synthetic failure", prompt)

    def test_prompt_prioritizes_test_assertion_evidence(self) -> None:
        prompt = build_prompt({"failed_step": "Run pytest"})
        self.assertIn("means classification TEST_FAILURE", prompt)
        self.assertIn("next_action must be", prompt)
        self.assertIn("INSPECT_IMPLEMENTATION_AND_ASSERTION", prompt)
        self.assertIn("unless the evidence explicitly says a dependency is missing", prompt)


if __name__ == "__main__":
    unittest.main()
