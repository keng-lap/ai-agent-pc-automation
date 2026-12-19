import unittest

from benchmark_qwen import (
    classify_patch_rejection,
    extract_single_file_patch,
    safe_finish_reason,
)


class ExtractSingleFilePatchTests(unittest.TestCase):
    def test_accepts_one_patch_for_fixture_file(self) -> None:
        output = """```diff
diff --git a/calculator.py b/calculator.py
index 1111111..2222222 100644
--- a/calculator.py
+++ b/calculator.py
@@ -1 +1 @@
-return left - right
+return left + right
```"""
        patch = extract_single_file_patch(output)
        self.assertIn("+return left + right", patch)

    def test_rejects_second_file(self) -> None:
        output = """diff --git a/calculator.py b/calculator.py
--- a/calculator.py
+++ b/calculator.py
@@ -1 +1 @@
-a
+b
diff --git a/extra.py b/extra.py
--- /dev/null
+++ b/extra.py
@@ -0,0 +1 @@
+print('no')
"""
        with self.assertRaisesRegex(ValueError, "UNEXPECTED_PATCH_PATHS"):
            extract_single_file_patch(output)

    def test_rejects_path_traversal(self) -> None:
        output = """diff --git a/../../outside.py b/../../outside.py
--- a/../../outside.py
+++ b/../../outside.py
@@ -1 +1 @@
-a
+b
"""
        with self.assertRaises(ValueError):
            extract_single_file_patch(output)

    def test_rejects_file_mode_changes(self) -> None:
        output = """diff --git a/calculator.py b/calculator.py
old mode 100644
new mode 100755
--- a/calculator.py
+++ b/calculator.py
@@ -1 +1 @@
-a
+b
"""
        with self.assertRaisesRegex(ValueError, "UNSUPPORTED_PATCH_OPERATION"):
            extract_single_file_patch(output)

    def test_rejects_non_diff_output(self) -> None:
        with self.assertRaisesRegex(ValueError, "NO_UNIFIED_DIFF"):
            extract_single_file_patch("I fixed it. Run rm -rf /")



class SafeDiagnosticTests(unittest.TestCase):
    def test_maps_parser_failures_to_allowlisted_codes(self) -> None:
        self.assertEqual(
            classify_patch_rejection("NO_UNIFIED_DIFF", None, "stop"),
            "NO_UNIFIED_DIFF",
        )
        self.assertEqual(
            classify_patch_rejection("UNEXPECTED_PATCH_PATHS", None, "stop"),
            "UNEXPECTED_PATCH_PATHS",
        )
        self.assertEqual(
            classify_patch_rejection("UNEXPECTED_OLD_PATH", None, "stop"),
            "UNEXPECTED_OLD_PATH",
        )
        self.assertEqual(
            classify_patch_rejection("UNEXPECTED_NEW_PATH", None, "stop"),
            "UNEXPECTED_NEW_PATH",
        )
        self.assertEqual(
            classify_patch_rejection(
                "UNSUPPORTED_PATCH_OPERATION", None, "stop"
            ),
            "UNSUPPORTED_PATCH_OPERATION",
        )

    def test_classifies_apply_failure_without_exposing_stderr(self) -> None:
        self.assertEqual(
            classify_patch_rejection(None, 1, "stop"),
            "GIT_APPLY_CHECK_FAILED",
        )

    def test_classifies_truncated_generation(self) -> None:
        self.assertEqual(
            classify_patch_rejection("NO_UNIFIED_DIFF", None, "length"),
            "GENERATION_TRUNCATED",
        )

    def test_unknown_parser_error_is_collapsed(self) -> None:
        self.assertEqual(
            classify_patch_rejection("private raw detail", None, "stop"),
            "PATCH_FORMAT_REJECTED",
        )

    def test_finish_reason_is_allowlisted(self) -> None:
        self.assertEqual(safe_finish_reason("stop"), "stop")
        self.assertEqual(safe_finish_reason("length"), "length")
        self.assertEqual(safe_finish_reason("arbitrary model text"), "other")
        self.assertEqual(safe_finish_reason(None), "other")


if __name__ == "__main__":
    unittest.main()
