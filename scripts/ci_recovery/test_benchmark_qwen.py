import unittest

from benchmark_qwen import extract_single_file_patch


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


if __name__ == "__main__":
    unittest.main()
