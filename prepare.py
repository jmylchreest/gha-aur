"""Render a trusted recipe as an unprivileged Arch user. Never load a publishing key here."""
import argparse
import os

import hashlib
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from cargo_git import cargo_git
from generate import configuration, generate, settings
from common import fields, names, run, validate


def fetch(url, cache):
    path = cache / hashlib.sha256(url.encode()).hexdigest()
    if not path.exists():
        if not url.startswith(("https://github.com/", "https://raw.githubusercontent.com/")):
            raise ValueError(f"Unsupported source {url}")
        run("curl", "-fsSL", "--retry", "3", "--proto", "=https", "-o", path.with_suffix(".part"), url)
        path.with_suffix(".part").rename(path)
    return path


def checksum(url, cache):
    with fetch(url, cache).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def candidates_for(root, package):
    candidates = []
    for path in root.glob("**/PKGBUILD*"):
        if path.is_file() and re.search(rf"""^pkgname=['"]?{re.escape(package)}['"]?$""", path.read_text(), re.M):
            candidates.append(path)
    return candidates


def recipe_for(root, package):
    candidates = candidates_for(root, package)
    strategy = os.getenv("RECIPE", "auto")
    if strategy in ("template", "existing"):
        candidates = [p for p in candidates if (p.suffix == ".template") == (strategy == "template")]
    if len(candidates) != 1:
        raise ValueError(f"Expected one recipe for {package}, found {candidates}")
    return candidates[0]


def prepare_git(template, dest, check):
    # The maintainer owns both the version function and the source trust pins.
    shutil.copyfile(template, dest / "PKGBUILD")
    run("bash", "-n", "PKGBUILD", cwd=dest)
    for item in re.findall(r"^install=([a-z0-9_.+-]+[.]install)$", template.read_text(), re.M):
        shutil.copyfile(template.parent / item, dest / item)
    info = run("makepkg", "--printsrcinfo", cwd=dest)
    meta = fields(info)
    if "LICENSE" in meta.get("source", []):
        asset = template.parent / "LICENSE"
        shutil.copyfile(asset if asset.is_file() else Path("LICENSE"), dest / "LICENSE")
    (dest / ".SRCINFO").write_text(info + "\n")
    validate(dest, dest.name)
    if subprocess.run(["bash", "-c", "source ./PKGBUILD && declare -F pkgver >/dev/null"], cwd=dest).returncode:
        print(f"::warning::{dest.name} has no usable pkgver() function")
        if check != "off":
            raise ValueError(f"Missing pkgver() for {dest.name}")
    if check == "off":
        return
    # makepkg updates the seed and pkgrel in place. Never publish that scratch copy.
    with tempfile.TemporaryDirectory() as tmp:
        probe = shutil.copytree(dest, Path(tmp) / "probe")
        args = ["makepkg", "--nobuild", "--nodeps", "--noconfirm"]
        if check == "sources":
            args.append("--noprepare")
        subprocess.run(args, cwd=probe, check=True)
        checked = fields(run("makepkg", "--printsrcinfo", cwd=probe))
        print(f"{dest.name} pkgver() => {checked['pkgver'][0]}", flush=True)


def render(package, root, out, tag, cache, check="off"):
    template = recipe_for(root, package)
    text = template.read_text()
    dest = out / package
    dest.mkdir(parents=True)
    if package.endswith("-git"):
        prepare_git(template, dest, check)
        return
    version = tag.removeprefix("v")
    if not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", tag):
        raise ValueError("Expected a stable tag")
    commit = run("git", "rev-parse", f"refs/tags/{tag}^{{commit}}")
    text = text.replace("{{COMMIT}}", commit[:7])
    if re.search(r"^pkgver=[0-9]", text, re.M) and f"pkgver={version}\n" not in text:
        text = re.sub(r"^pkgrel=.*$", "pkgrel=1", text, flags=re.M)
    text = re.sub(r"^pkgver=.*$", f"pkgver={version}", text, flags=re.M)
    text = text.replace("{{VERSION}}", version).replace("@VERSION@", version)
    text = text.replace("{{AUR_MAINTAINER}}", "Project maintainers")
    recipe = dest / "PKGBUILD"
    recipe.write_text(text)
    run("bash", "-n", recipe)
    for item in re.findall(r"^install=([a-z0-9_.+-]+)$", text, re.M):
        if not re.fullmatch(r"[a-z0-9_.+-]+\.install", item):
            raise ValueError(item)
        shutil.copyfile(template.parent / item, dest / item)
    info = fields(run("makepkg", "--printsrcinfo", cwd=dest))
    for key, sources in info.items():
        if not re.fullmatch("source(_[a-z0-9_]+)?", key):
            continue
        sums = []
        for source in sources:
            url = source.split("::")[-1]
            if url == "LICENSE":
                shutil.copyfile("LICENSE", dest / url)
                sums.append(hashlib.sha256((dest / url).read_bytes()).hexdigest())
            else:
                sums.append(checksum(url, cache))
        name = key.replace("source", "sha256sums", 1)
        value = name + "=(" + " ".join(repr(s) for s in sums) + ")"
        text, count = re.subn(rf"^{name}=\([^)]*\)", value, text, flags=re.M)
        if count != 1:
            raise ValueError(f"Expected one {name} in {template}")
    recipe.write_text(text)
    srcinfo = run("makepkg", "--printsrcinfo", cwd=dest)
    (dest / ".SRCINFO").write_text(srcinfo + "\n")
    validate(dest, package)
    print(package, version, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("packages")
    parser.add_argument("tag")
    parser.add_argument("output", type=Path)
    parser.add_argument("--cache", type=Path)
    parser.add_argument("--root", type=Path, default=Path("contrib/aur"))
    parser.add_argument("--check-pkgver", choices=("off", "sources", "prepare"), default="off")
    args = parser.parse_args()
    cache = args.cache or args.output.parent / "aur-downloads"
    cache.mkdir(exist_ok=True, parents=True)
    strategy = os.getenv("RECIPE", "auto")
    if strategy not in ("auto", "generate", "existing", "template"):
        raise ValueError("Invalid recipe selection")
    config = configuration(args.root) if strategy in ("auto", "generate") else {}
    repo = os.getenv("GITHUB_REPOSITORY", "")
    selected = args.packages or (repo.split("/")[-1] + "-bin" if strategy == "generate" else "")
    for name in names(selected):
        if strategy == "generate" or name in config.get("packages", {}):
            if strategy == "auto" and candidates_for(args.root, name):
                raise ValueError(f"Ambiguous generated and existing recipes for {name}")
            if not config.get("packages"):
                config["packages"] = {name: {}}
            spec = settings(config, name)
            for key in ("description", "license"):
                if os.getenv(key.upper()):
                    spec[key] = os.environ[key.upper()]
            dest = args.output / name
            dest.mkdir(parents=True)
            if name.endswith("-git"):
                with tempfile.TemporaryDirectory() as scratch:
                    template = Path(scratch) / "PKGBUILD"
                    template.write_text(cargo_git(name, repo, spec))
                    prepare_git(template, dest, args.check_pkgver)
                continue
            if not re.fullmatch(r"v[0-9]+[.][0-9]+[.][0-9]+", args.tag):
                raise ValueError("Expected a stable release tag")

            def download(link):
                if link == "LICENSE":
                    return Path(shutil.copyfile("LICENSE", dest / link))
                return fetch(link, cache)
            recipe = generate(name, args.tag[1:], repo, spec, download)
            (dest / "PKGBUILD").write_text(recipe)
            run("bash", "-n", "PKGBUILD", cwd=dest)
            info = run("makepkg", "--printsrcinfo", cwd=dest)
            (dest / ".SRCINFO").write_text(info + "\n")
            validate(dest, name)
            print(name, args.tag, "generated", flush=True)
        else:
            render(name, args.root, args.output, args.tag, cache, args.check_pkgver)
