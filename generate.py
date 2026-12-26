"""Generate binary recipes from explicit release layouts, without executing config."""
import hashlib
import os
import re
import shlex
import tarfile
import tomllib
from pathlib import Path

CPUS = {"x86_64": "amd64", "aarch64": "arm64", "any": "any"}
ARRAYS = ("depends", "optdepends", "provides", "conflicts", "replaces", "options", "backup")
KEYS = set(ARRAYS) | {"description", "license", "architectures", "pkgrel", "archive", "root",
                      "binaries", "files", "services", "sysusers", "sbom", "downloads", "raw",
                      "license-file", "readme", "doc-name", "license-name", "local-license"}
quote = shlex.quote


def configuration(root):
    inline = os.getenv("CONFIG", "")
    file = os.getenv("CONFIG_FILE", "")
    if inline and file:
        raise ValueError("Choose config or config-file")
    file, _, selector = file.partition("#")
    path = Path(file) if file else root / "packages.toml"
    if inline or (file and path.suffix in (".yaml", ".yml")):
        import yaml
        data = yaml.safe_load(inline or path.read_text())
        if selector:
            for key in selector.split("."):
                data = data[key]
            if not isinstance(data, str) or "${{" in data:
                raise ValueError("Expected a literal workflow config block")
            data = yaml.safe_load(data)
    elif selector:
        raise ValueError("Selectors require YAML")
    elif file or path.is_file():
        data = tomllib.loads(path.read_text())
    else:
        data = {}
    if not isinstance(data, dict) or data.keys() - {"defaults", "packages"}:
        raise ValueError("Expected defaults and packages")
    if not isinstance(data.get("defaults", {}), dict) or not isinstance(data.get("packages", {}), dict):
        raise ValueError("Expected mappings for defaults and packages")
    return data


def safe(path):
    if not re.fullmatch(r"[a-zA-Z0-9_+.][a-zA-Z0-9_+./-]*", path) or any(
            part in ("", ".", "..") for part in path.split("/")):
        raise ValueError(f"Invalid path {path!r}")
    return path


def array(key, values):
    if not isinstance(values, list) or not all(isinstance(v, str) and "\n" not in v for v in values):
        raise ValueError(f"Expected a list of strings for {key}")
    return key + "=(" + " ".join(map(quote, values)) + ")"


def generate(pkg, version, repo, spec, download):
    if not re.fullmatch(r"[a-z0-9][a-z0-9.+_-]*-bin", pkg) or not re.fullmatch(
            r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo):
        raise ValueError("Expected owner/repository and a -bin package")
    if spec.keys() - KEYS:
        raise ValueError(f"Unknown options {spec.keys() - KEYS}")
    if not re.fullmatch(r"[0-9]+[.][0-9]+[.][0-9]+(?:[-+][a-zA-Z0-9.+-]+)?", version):
        raise ValueError("Invalid version")
    name = pkg[:-4]
    url = "https://github.com/" + repo
    release = f"{url}/releases/download/v{version}/"
    arches = spec.get("architectures", ["x86_64"])
    if not arches or len(set(arches)) != len(arches) or set(arches) - CPUS.keys() or (
            "any" in arches and len(arches) > 1):
        raise ValueError("Invalid architectures")
    desc = spec["description"]
    revision = spec.get("pkgrel", 1)
    for key in ("local-license", "license-file", "readme", "sbom"):
        if key in spec and type(spec[key]) != bool:
            raise ValueError(f"Expected boolean for {key}")
    if not spec["license"].strip() or not desc.strip() or "\n" in desc or type(revision) != int or revision < 1:
        raise ValueError("Invalid description or pkgrel")
    lines = ["# Maintainer: Project maintainers", f"pkgname={pkg}", f"pkgver={version}",
             f"pkgrel={revision}", "pkgdesc=" + quote(desc), "url=" + url,
             array("arch", arches), array("license", [spec["license"]])]
    for key in ARRAYS:
        values = spec.get(key, [name] if key in ("provides", "conflicts") else [])
        if values:
            lines.append(array(key, [v.replace("{version}", version).replace("{name}", name)
                                     for v in values] if isinstance(values, list) else values))

    installs = {}
    def install(src, dest, mode=644, arch_alias=False):
        safe(src)
        if safe(dest) in installs or not dest.startswith(("usr/", "etc/")):
            raise ValueError(f"Invalid or duplicate destination {dest}")
        if arch_alias:
            src = src.replace(f"-{version}-{arches[0]}", f"-{version}-" + "${CARCH}")
        installs[dest] = f'  install -Dm{mode} "$srcdir/{src}" "$pkgdir/{dest}"'

    def add(group, link, alias=None):
        file = download(link)
        group.append(((alias + "::" if alias else "") + link,
                      hashlib.sha256(file.read_bytes()).hexdigest()))
        return file

    def emit(suffix, group):
        if group:
            lines.extend(["", array("source" + suffix, [s for s, _ in group]),
                          array("sha256sums" + suffix, [h for _, h in group])])

    common = []
    for i, (pattern, dst) in enumerate(spec.get("downloads", {}).items()):
        item = safe(pattern.replace("{name}", name))
        link = ("https://raw.githubusercontent.com/" + repo + f"/v{version}/" + item[5:]
                if item.startswith("repo/") else release + item)
        alias = f"{pkg}-{version}-extra{i}"
        add(common, link, alias)
        install(alias, dst)
    lic = "usr/share/licenses/" + spec.get("license-name", pkg) + "/LICENSE"
    files = dict(spec.get("files", {}))
    for service in spec.get("services", []):
        files[service] = "usr/lib/systemd/system/" + Path(service).name
    raw = spec.get("raw", {})
    if spec.get("license-file", not raw and not spec.get("local-license")):
        files["LICENSE"] = lic
    if spec.get("readme", not raw):
        files["README.md"] = "usr/share/doc/" + spec.get("doc-name", pkg) + "/README.md"
    bins = spec.get("binaries", [] if raw else [name])
    if not isinstance(bins, list):
        raise ValueError("Expected binaries list")
    for arch in arches:
        group = common if len(arches) == 1 else []
        def expand(value):
            return safe(value.replace("{name}", name).replace("{version}", version)
                        .replace("{arch}", arch).replace("{cpu}", CPUS[arch]))
        if raw:
            if bins or files or spec.get("sbom") or "archive" in spec:
                raise ValueError("Raw binaries cannot use archive options")
            for i, (pattern, binary) in enumerate(raw.items()):
                alias = f"{pkg}-{version}-{arch}-{i}"
                add(group, release + expand(pattern), alias)
                if arch == arches[0]:
                    install(alias, "usr/bin/" + binary, 755, True)
        else:
            asset = expand(spec.get("archive", "{name}_{version}_linux_{cpu}.tar.gz"))
            path = add(group, release + asset, f"{pkg}-{version}-{arch}-{asset}")
            if len(arches) > 1 and any(k in v for v in [spec.get("root", ""), *bins, *files]
                                       for k in ("{arch}", "{cpu}")):
                raise ValueError("Multi-architecture archives need a common internal layout")
            prefix = expand(spec["root"]) + "/" if spec.get("root") else ""
            with tarfile.open(path) as archive:
                members = {}
                for item in archive:
                    if item.isfile():
                        key = item.name.removeprefix("./")
                        if key in members:
                            raise ValueError(f"Duplicate file {key}")
                        members[key] = item
                entries = [(b, "usr/bin/" + Path(b.replace("{name}", name)).name, 755) for b in bins]
                entries += [(src, dst, 644) for src, dst in files.items()]
                for src, dst, mode in entries:
                    key = prefix + expand(src)
                    if key not in members:
                        raise ValueError(f"{asset} lacks {key}")
                    if arch == arches[0]:
                        install(key, dst.replace("{name}", name), mode)
            if spec.get("sbom"):
                alias = f"{pkg}-{version}-{arch}.spdx.json"
                add(group, release + asset.removesuffix(".tar.gz") + "_sbom.spdx.json", alias)
                if arch == arches[0]:
                    install(alias, f"usr/share/doc/{pkg}/sbom.spdx.json", arch_alias=True)
        if group is not common:
            emit("_" + arch, group)
    if spec.get("local-license"):
        add(common, "LICENSE")
        install("LICENSE", lic)
    emit("", common)
    if not installs:
        raise ValueError("Empty package")
    lines.extend(["", "package() {"])
    lines.extend(installs.values())
    if "sysusers" in spec:
        lines.extend(['  install -dm755 "$pkgdir/usr/lib/sysusers.d"',
                      "  printf '%s' " + quote(spec["sysusers"]) +
                      f' > "$pkgdir/usr/lib/sysusers.d/{name}.conf"'])
    return "\n".join(lines + ["}", ""])


def settings(data, package):
    return {**data.get("defaults", {}), **data["packages"][package]}


if __name__ == "__main__":
    # Release attachments are rendered before the assets are available on GitHub.
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("version")
    parser.add_argument("assets", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    config = configuration(Path("contrib/aur"))
    def attachment(link):
        if "/releases/download/" not in link:
            raise ValueError("Attachments require release assets only")
        return args.assets / Path(link).name

    for package in config["packages"]:
        if package.endswith("-git"):
            continue
        recipe = generate(package, args.version, os.environ["GITHUB_REPOSITORY"],
                          settings(config, package), attachment)
        directory = args.out / package
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "PKGBUILD").write_text(recipe)
