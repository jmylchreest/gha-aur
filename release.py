"""Attach already prepared files without executing project code or replacing assets."""
import hashlib
import io
import json
import os
import re
import tarfile
import tempfile
from pathlib import Path

from common import names, run, validate


def prepare(root, packages, out):
    for package in names(packages):
        directory = root / package
        validate(directory, package)
        (out / f"{package}.PKGBUILD").write_bytes((directory / "PKGBUILD").read_bytes())
        if len(list(directory.iterdir())) > 2:
            # Preserve local sources, .install hooks and metadata together for makepkg.
            with tarfile.open(out / f"{package}.aur.tar.xz", "w:xz") as archive:
                for file in sorted(directory.iterdir()):
                    data = file.read_bytes()
                    info = tarfile.TarInfo(f"{package}/{file.name}")
                    info.size = len(data)
                    archive.addfile(info, io.BytesIO(data))


def pending(out, release, tag):
    if release["tag_name"] != tag or release["draft"] or release["prerelease"]:
        raise ValueError("Expected an existing stable release")
    assets = {a["name"]: a.get("digest") for a in release["assets"]}
    missing = []
    for file in sorted(out.iterdir()):
        if file.name not in assets:
            missing.append(file)
        elif assets[file.name] != "sha256:" + hashlib.sha256(file.read_bytes()).hexdigest():
            raise ValueError(f"Refusing to replace {file.name}")
    return missing


if __name__ == "__main__":
    tag = os.environ["TAG"]
    repo = os.environ["GITHUB_REPOSITORY"]
    if not re.fullmatch(r"v[0-9]+[.][0-9]+[.][0-9]+", tag):
        raise ValueError("Expected vX.Y.Z")

    def release():
        return json.loads(run("gh", "api", f"repos/{repo}/releases/tags/{tag}"))

    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp)
        prepare(Path(os.environ["OUTPUT"]), os.environ["PACKAGES"], out)
        missing = pending(out, release(), tag)
        if missing:
            run("gh", "release", "upload", tag, "--repo", repo, *missing)
            if pending(out, release(), tag):
                raise ValueError("Release verification failed")
