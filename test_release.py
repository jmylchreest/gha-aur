import hashlib
import tarfile
import tempfile
import unittest
from pathlib import Path

from release import prepare, pending


class Attachments(unittest.TestCase):
    def test_retry_and_extras(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pkg = root / "example"
            pkg.mkdir()
            (pkg / ".SRCINFO").write_text("pkgbase = example\npkgname = example\n")
            (pkg / "PKGBUILD").write_text("exit 1")
            (pkg / "example.install").write_text("exit 2")
            release = dict(tag_name="v1.0.0", draft=False, prerelease=False, assets=[])
            for n in range(2):
                out = root / str(n)
                out.mkdir()
                prepare(root, "example", out)
                with tarfile.open(out / "example.aur.tar.xz") as archive:
                    self.assertIn("example/example.install", archive.getnames())
                self.assertEqual(len(pending(out, release, "v1.0.0")), 2 if n == 0 else 0)
                release["assets"] = [dict(name=p.name, digest="sha256:" +
                                          hashlib.sha256(p.read_bytes()).hexdigest()) for p in out.iterdir()]
            release["assets"][0]["digest"] = None
            with self.assertRaisesRegex(ValueError, "replace"):
                pending(out, release, "v1.0.0")
            release["prerelease"] = True
            with self.assertRaisesRegex(ValueError, "stable"):
                pending(out, release, "v1.0.0")


if __name__ == "__main__":
    unittest.main()
