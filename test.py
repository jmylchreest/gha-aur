import os
import tempfile
import unittest
from pathlib import Path

from common import run
from publish import stage, push


class Publication(unittest.TestCase):
    def test_release(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            remote = base / "remote.git"
            run("git", "init", "-q", "--bare", "-b", "master", remote)
            src = base / "ready"
            src.mkdir()
            env = dict(os.environ, TAG="v1.0.0", GIT_CONFIG_GLOBAL=os.devnull)
            (src / "PKGBUILD").write_text("exit 1")
            info = src / ".SRCINFO"
            info.write_text("pkgbase = demo\npkgname = demo\npkgver = 1.0.0\npkgrel = 1\nsha256sums = a\n")
            self.assertTrue(stage("demo", src, remote, base / "first", env))
            push(base / "first", env)
            self.assertFalse(stage("demo", src, remote, base / "repeat", env))
            (src / "PKGBUILD").write_text("changed")
            with self.assertRaisesRegex(ValueError, "pkgrel"):
                stage("demo", src, remote, base / "changed", env)
            info.write_text(info.read_text().replace("sums = a", "sums = b"))
            with self.assertRaisesRegex(ValueError, "bytes"):
                stage("demo", src, remote, base / "bytes", env)
            env["TAG"] = "v0.9.0"
            info.write_text(info.read_text().replace("1.0.0", "0.9.0"))
            with self.assertRaisesRegex(ValueError, "Downgrade"):
                stage("demo", src, remote, base / "older", env)
            (src / "LICENSE").symlink_to(info)
            with self.assertRaises(ValueError):
                stage("demo", src, remote, base / "link", env)


if __name__ == "__main__":
    unittest.main()
