import hashlib
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from cargo_git import cargo_git
from generate import settings
from prepare import render


class GitRecipes(unittest.TestCase):
    def probe(self, function, mode="sources", digest=None):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            recipe = base / "PKGBUILD"
            (base / "LICENSE").write_bytes(b"local")
            digest = digest or hashlib.sha256(b"local").hexdigest()
            recipe.write_text(f"""pkgname=demo-git
pkgver=r5
pkgrel=2
arch=(any)
source=(LICENSE)
sha256sums=('{digest}')
{function}
package() {{ :; }}
""")
            render("demo-git", base, base / "out", "", base, mode)
            dest = base / "out/demo-git"
            self.assertEqual(recipe.read_bytes(), (dest / "PKGBUILD").read_bytes())
            self.assertIn("pkgver = r5", (dest / ".SRCINFO").read_text())
            self.assertFalse((dest / "src").exists())

    def test_cargo(self):
        spec = {"build-system": "cargo", "seed": "1.2.3", "description": "A workspace",
                "license": "MIT", "architectures": ["x86_64", "aarch64"]}
        data = {"packages": {"demo-git": spec, "demo-bin": {}, "demo-tools-bin": {}}}
        recipe = cargo_git("demo-git", "owner/demo", settings(data, "demo-git"))
        self.assertNotIn("demo-tools", recipe)
        solo = cargo_git("demo-git", "owner/demo", spec)
        self.assertIn("conflicts=(demo)", solo)
        custom = cargo_git("demo-git", "owner/demo", dict(spec, provides=["alias"], conflicts=[]))
        self.assertIn("provides=(alias)", custom)
        self.assertNotIn("conflicts=", custom)
        self.assertIn("cargo fetch --locked", recipe)
        self.assertIn("cargo test --frozen --release --workspace", recipe)
        self.assertIn('arch_pkgver "$srcdir/demo"', recipe)
        self.assertIn("_lto_objects", recipe)
        self.assertIn('*-flto*) export CFLAGS="$CFLAGS -ffat-lto-objects" ;;', recipe)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "PKGBUILD").write_text(recipe)
            render("demo-git", root, root / "ready", "", root)
            info = (root / "ready/demo-git/.SRCINFO").read_text()
            self.assertIn("provides = demo=1.2.3", info)
            self.assertIn("conflicts = demo-bin", info)
        for key, value in [("branch", "$(id)"), ("binary", "../bin"), ("seed", "v1-1"),
                           ("architectures", ["any"]), ("build-system", "unknown")]:
            with self.assertRaises(ValueError):
                cargo_git("demo-git", "owner/demo", {**spec, key: value})

    def test_lto_objects(self):
        spec = {"build-system": "cargo", "seed": "1.2.3", "description": "A workspace",
                "license": "MIT"}
        recipe = cargo_git("demo-git", "owner/demo", spec)
        # makepkg adds its LTO flags for the build functions, so the guard must run there.
        self.assertNotIn("export CFLAGS", recipe.split("_lto_objects() {", 1)[0])
        self.assertRegex(recipe, r'build\(\) \{\n    cd "\$srcdir/demo"\n    _lto_objects\n')
        self.assertRegex(recipe, r'check\(\) \{\n    cd "\$srcdir/demo"\n    _lto_objects\n')
        guard = re.search(r"_lto_objects\(\) \{\n.*?\n\}", recipe, re.S)
        self.assertIsNotNone(guard)

        def flags(cflags):
            return subprocess.check_output(
                ["bash", "-c", guard.group(0) + '\n_lto_objects\nprintf %s "$CFLAGS"'],
                env={**os.environ, "CFLAGS": cflags}, text=True)

        self.assertEqual(flags("-O2 -flto=auto"), "-O2 -flto=auto -ffat-lto-objects")
        self.assertEqual(flags("-O2"), "-O2")

    def test_custom(self):
        self.probe('pkgver(){ printf r12; }')

    def test_prepare(self):
        self.probe('prepare() { echo r9 > revision; }\npkgver() { cat revision; }', 'prepare')

    def test_bad_output(self):
        with self.assertRaises(subprocess.CalledProcessError):
            self.probe('pkgver() { echo invalid-version; }')

    def test_wrong_digest(self):
        with self.assertRaises(subprocess.CalledProcessError):
            self.probe('pkgver() { echo r2; }', digest="0" * 64)

    def test_missing(self):
        with self.assertRaisesRegex(ValueError, 'Missing pkgver'):
            self.probe('')


if __name__ == "__main__":
    unittest.main()
