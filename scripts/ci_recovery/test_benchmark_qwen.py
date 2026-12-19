import subprocess
import tempfile
import unittest
from pathlib import Path

from benchmark_qwen import (
    build_single_file_patch,
    classify_git_apply_stderr,
    classify_patch_rejection,
    extract_replacement_source,
    model_runtime_options,
    extract_single_file_patch,
    safe_finish_reason,
    validate_replacement_source,
)


class ModelRuntimeConfigurationTests(unittest.TestCase):
    def test_uses_explicit_chatml_template_and_bounded_cpu_settings(self) -> None:
        options = model_runtime_options(threads=4)
        self.assertEqual(options["chat_format"], "chatml")
        self.assertEqual(options["n_ctx"], 4096)
        self.assertEqual(options["n_threads"], 4)
        self.assertEqual(options["n_batch"], 128)
        self.assertIs(options["verbose"], False)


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



class ModelSourceRepairTests(unittest.TestCase):
    VALID_SOURCE = '''def add(left: int, right: int) -> int:
    """Return the sum of two integers."""
    return left + right
'''

    def test_extracts_complete_source_from_model_fence(self) -> None:
        source = extract_replacement_source(
            "```python\n" + self.VALID_SOURCE + "```"
        )
        self.assertEqual(source, self.VALID_SOURCE)
        validate_replacement_source(source)

    def test_rejects_model_authored_diff(self) -> None:
        with self.assertRaisesRegex(ValueError, "INVALID_REPLACEMENT_FORMAT"):
            extract_replacement_source("diff --git a/calculator.py b/calculator.py")

    def test_rejects_imports_and_extra_module_content(self) -> None:
        unsafe = "import os\n" + self.VALID_SOURCE
        with self.assertRaisesRegex(ValueError, "UNEXPECTED_MODULE_CONTENT"):
            validate_replacement_source(unsafe)

    def test_rejects_changed_public_signature(self) -> None:
        changed = self.VALID_SOURCE.replace("right: int", "other: int")
        with self.assertRaisesRegex(ValueError, "UNEXPECTED_FUNCTION_SIGNATURE"):
            validate_replacement_source(changed)

    def test_builds_and_applies_patch_in_isolated_directory(self) -> None:
        original = self.VALID_SOURCE.replace("left + right", "left - right")
        patch = build_single_file_patch(original, self.VALID_SOURCE)
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory)
            target = workspace / "calculator.py"
            target.write_text(original, encoding="utf-8")
            check = subprocess.run(
                ["git", "apply", "--check"],
                input=patch,
                cwd=workspace,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(check.returncode, 0, check.stderr)
            applied = subprocess.run(
                ["git", "apply"],
                input=patch,
                cwd=workspace,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(applied.returncode, 0, applied.stderr)
            self.assertEqual(target.read_text(encoding="utf-8"), self.VALID_SOURCE)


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

    def test_classifies_git_apply_stderr_to_allowlisted_codes(self) -> None:
        cases = {
            "error: corrupt patch at line 4": "GIT_APPLY_CORRUPT_PATCH",
            "error: patch failed: calculator.py:1\nerror: calculator.py: patch does not apply": (
                "GIT_APPLY_CONTEXT_MISMATCH"
            ),
            "error: No valid patches in input (allow with --allow-empty)": (
                "GIT_APPLY_NO_VALID_PATCH"
            ),
            "error: unrecognized input": "GIT_APPLY_INVALID_INPUT",
            "untrusted model-controlled detail": "GIT_APPLY_REJECTED",
        }
        for stderr, expected in cases.items():
            with self.subTest(expected=expected):
                self.assertEqual(classify_git_apply_stderr(stderr), expected)

    def test_classifies_apply_failure_without_exposing_stderr(self) -> None:
        self.assertEqual(
            classify_patch_rejection(
                None, 1, "stop", "error: patch does not apply: private text"
            ),
            "GIT_APPLY_CONTEXT_MISMATCH",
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
