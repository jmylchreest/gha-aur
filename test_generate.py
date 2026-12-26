import io
import os
from unittest.mock import patch
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path

from generate import configuration, generate


class BinaryRecipes(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.archive = self.root / "demo.tar.gz"
        with tarfile.open(self.archive, "w:gz") as out:
            for name in ("demo", "LICENSE", "README.md", "demo.service"):
                entry = tarfile.TarInfo(name)
                entry.size = 1
                out.addfile(entry, io.BytesIO(b"x"))

    def recipe(self, **options):
        spec = dict(description="User's demo $(false)", license="MIT")
        spec.update(options)
        return generate("demo-bin", "1.2.3", "owner/demo", spec, lambda _: self.archive)

    def test_workflow_config(self):
        file = self.root / "aur.yml"
        file.write_text("jobs:\n  preview:\n    with:\n      config: |\n        packages: {demo-bin: {license: MIT}}\n")
        with patch.dict(os.environ, CONFIG_FILE=str(file) + "#jobs.preview.with.config", CONFIG=""):
            self.assertEqual(configuration(self.root)["packages"]["demo-bin"]["license"], "MIT")

    def test_minimal(self):
        (self.root / "PKGBUILD").write_text(self.recipe())
        info = subprocess.check_output(["makepkg", "--printsrcinfo"], cwd=self.root, text=True)
        self.assertIn("pkgdesc = User's demo $(false)", info)
        self.assertIn("/v1.2.3/demo_1.2.3_linux_amd64.tar.gz", info)
        self.assertIn("provides = demo", info)

    def test_service(self):
        recipe = self.recipe(architectures=["aarch64", "x86_64"], sbom=True,
                             services=["demo.service"], sysusers="u demo -\n")
        self.assertIn("source_aarch64=", recipe)
        self.assertIn("linux_arm64_sbom.spdx.json", recipe)
        self.assertIn("usr/lib/systemd/system/demo.service", recipe)
        self.assertIn("usr/lib/sysusers.d/demo.conf", recipe)

    def test_raw(self):
        recipe = self.recipe(raw={"demo-{cpu}": "demo"}, downloads={"repo/LICENSE": "usr/share/demo/LICENSE"})
        self.assertIn("raw.githubusercontent.com/owner/demo/v1.2.3/LICENSE", recipe)
        self.assertIn("usr/bin/demo", recipe)

    def test_reject(self):
        for options in (dict(binaries=["missing"]), dict(binaries=["demo", "demo"]),
                        dict(files={"demo": "usr/../etc/demo"}), dict(files={"demo": "usr/$(id)"}),
                        dict(architectures=["unknown"]), dict(typo=True), dict(readme="false")):
            with self.subTest(options=options), self.assertRaises(ValueError):
                self.recipe(**options)


if __name__ == "__main__":
    unittest.main()
