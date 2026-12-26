import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from validate import dependencies, matrix, metadata, plan, smoke_tests, upgrades, run, variants


class Validation(unittest.TestCase):
    def test_siblings(self):
        both = {"arch": ["x86_64", "aarch64"]}
        meta = {
            "hub-bin": {**both, "provides": ["hub=1"]},
            "hub-git": {**both, "provides": ["hub=2"]},
            "plugin": {"arch": ["any"], "depends": ["hub>=1"]},
            "app": {**both, "makedepends": ["plugin"], "checkdepends": ["hub-bin"]},
        }
        self.assertEqual(plan(meta, "aarch64")["app"], ["hub-bin", "plugin"])

    def test_arch_specific_dependencies(self):
        self.assertEqual(dependencies({"depends": ["libgcc"], "depends_aarch64": ["foo"],
                                       "depends_x86_64": ["bar"]}, "aarch64"), ["libgcc", "foo"])

    def test_any_with_arch_specific_sibling(self):
        meta = {"bar": {"arch": ["x86_64"]},
                "meta": {"arch": ["any"], "depends": ["bar"]}}
        self.assertEqual(matrix(meta, "auto")["include"], [{"arch": "x86_64", "runner": "ubuntu-24.04"}])
        with self.assertRaises(ValueError):
            matrix(meta, "aarch64")

    def test_switch_only_mutual_variants(self):
        meta = {"app-git": {"conflicts": ["app", "app-bin", "app-plugin-bin"]},
                "app": {"conflicts": ["app-git"]}, "app-bin": {"conflicts": ["app-git"]},
                "app-plugin-bin": {"conflicts": ["app-git"]}}
        self.assertEqual(variants(meta, set(meta), "app-git", "x86_64"), ["app", "app-bin"])

    def test_cycle(self):
        with self.assertRaisesRegex(ValueError, "cycle"):
            plan({"a": {"arch": ["any"], "depends": ["b"]},
                  "b": {"arch": ["any"], "depends": ["a"]}}, "x86_64")

    def test_invalid_selection(self):
        for selection in ("self-hosted", "", "arm64"):
            with self.assertRaises(ValueError):
                matrix({"a": {"arch": ["any"]}}, selection)
        with self.assertRaises(ValueError):
            dependencies({"depends": ["--config"]}, "x86_64")

    def test_untrusted_options(self):
        for argv in ("echo hello", ["--help"], ["/usr/bin/../test"], [], [None]):
            with self.assertRaises(ValueError):
                smoke_tests({"a": argv})
        for supplied in ('{"b":"HEAD"}', '{"a":"--upload-pack"}', '{"a":"main"}'):
            with self.assertRaises(ValueError):
                upgrades(supplied, {"a": {}})

    def test_no_foreign_builds(self):
        with patch("platform.machine", return_value="aarch64"), self.assertRaises(ValueError):
            run(Path("."), "full", "x86_64", {}, "")

    def test_no_empty_or_symlinked_recipes(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaises(ValueError):
                metadata(root)
            (root / "example").symlink_to(root)
            with self.assertRaises(ValueError):
                metadata(root)


if __name__ == "__main__":
    unittest.main()
