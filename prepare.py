"""Render a trusted recipe as an unprivileged Arch user. Never load a publishing key here."""
import argparse
import hashlib
import re
import shutil
from pathlib import Path

from common import fields, names, run, validate


def checksum(url, cache):
    path = cache / hashlib.sha256(url.encode()).hexdigest()
    if not path.exists():
        if not url.startswith(("https://github.com/", "https://raw.githubusercontent.com/")):
            raise ValueError(f"Unsupported source {url}")
        run("curl", "-fsSL", "--retry", "3", "--proto", "=https", "-o", path.with_suffix(".part"), url)
        path.with_suffix(".part").rename(path)
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def recipe_for(root, package):
    candidates = []
    for path in root.glob("**/PKGBUILD*"):
        if path.is_file() and re.search(rf"""^pkgname=['"]?{re.escape(package)}['"]?$""", path.read_text(), re.M):
            candidates.append(path)
    if len(candidates) != 1:
        raise ValueError(f"Expected one recipe for {package}, found {candidates}")
    return candidates[0]


def git_recipe(text):
    # Keep the recipe's project-specific source directory.
    match = re.search(r"^pkgver\(\) \{\n( +cd [^\n]+)\n.*?^\}", text, re.M | re.S)
    if not match:
        raise ValueError("Expected pkgver() starting with cd")
    resolver = Path(__file__).with_name("resolve.sh").read_text()
    body = resolver + 'pkgver() {\n' + match[1] + ''' || return 1
    local version version_tag version_core arch_version next_version last_version last_tag
    local matched_tag is_tagged is_release is_prerelease commits
    resolve_version 'v*' glob '*-*' '' v || return 1
    printf '%s\\n' "$arch_version"
}'''
    return text[:match.start()] + body + text[match.end():]


def render(package, root, out, tag, cache):
    template = recipe_for(root, package)
    text = template.read_text()
    dest = out / package
    dest.mkdir(parents=True)
    vcs = package.endswith("-git")
    version = tag.removeprefix("v")
    if vcs:
        if "resolve_version() {" not in text:
            text = git_recipe(text)
        version = run("bash", "-ec", 'source "$1"; resolve_version "v*" glob "*-*" "" v; echo "$arch_version"',
                      "_", Path(__file__).with_name("resolve.sh").resolve())
    else:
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
            elif vcs and url.startswith("git+https://"):
                sums.append("SKIP")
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
    args = parser.parse_args()
    cache = args.cache or args.output.parent / "aur-downloads"
    cache.mkdir(exist_ok=True, parents=True)
    for name in names(args.packages):
        render(name, args.root, args.output, args.tag, cache)
