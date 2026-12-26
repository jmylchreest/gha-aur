import hashlib
import subprocess
import tempfile
import unittest
from pathlib import Path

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
