import re
import subprocess


def run(*args, **kwargs):
    return subprocess.check_output(args, text=True, **kwargs).rstrip("\n")


def names(value):
    result = value.split()
    if not result or any(not re.fullmatch(r"[a-z0-9][a-z0-9_+.-]*", n) for n in result):
        raise ValueError("Expected space-separated package bases")
    return result


def fields(text):
    data = {}
    for line in text.splitlines():
        key, sep, value = line.strip().partition(" = ")
        if sep:
            data.setdefault(key, []).append(value)
    return data


def validate(directory, package):
    if directory.is_symlink():
        raise ValueError(package)
    for path in directory.iterdir():
        if path.is_symlink() or not path.is_file() or not re.fullmatch(
            r"PKGBUILD|\.SRCINFO|LICENSE|[a-z0-9][a-z0-9_.+-]*\.install", path.name
        ):
            raise ValueError(path)
    meta = fields((directory / ".SRCINFO").read_text())
    if meta.get("pkgbase") != [package] or meta.get("pkgname") != [package]:
        raise ValueError(f"Unexpected metadata for {package}")
    if not (directory / "PKGBUILD").is_file():
        raise ValueError("Missing PKGBUILD")
    return meta
