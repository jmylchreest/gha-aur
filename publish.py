"""Publish allowlisted files without running code from the package or its checkout."""
import os
import re
import shutil
import tempfile
from pathlib import Path

from common import fields, names, run, validate


def version(data):
    epoch = data.get("epoch", ["0"])[0]
    return f"{epoch}:{data['pkgver'][0]}-{data['pkgrel'][0]}"


def stage(name, source, remote, repo, env):
    meta = validate(source, name)
    if not name.endswith("-git") and meta["pkgver"] != [env["TAG"].removeprefix("v")]:
        raise ValueError(f"Release mismatch for {name}")

    def git(*args):
        return run("git", *args, cwd=repo, env=env)

    repo.mkdir()
    git("init", "-q", "-b", "master")
    git("remote", "add", "origin", remote)
    if git("ls-remote", "origin", "refs/heads/master"):
        git("fetch", "-q", "origin", "refs/heads/master")
        git("checkout", "-q", "-B", "master", "FETCH_HEAD")
        old = validate_tree(repo, name)
        comparison = int(run("vercmp", version(meta), version(old)))
        if comparison < 0:
            raise ValueError(f"Downgrade refused for {name}")
        if not name.endswith("-git") and meta["pkgver"] == old["pkgver"]:
            for key in meta.keys() | old.keys():
                if key.startswith("sha256sums") and old.get(key) != meta.get(key):
                    raise ValueError(f"Changed release bytes for {name}")
        if not comparison and not name.endswith("-git"):
            if any((repo / p.name).read_bytes() != p.read_bytes() for p in source.iterdir()):
                raise ValueError(f"Changed recipe for {name} requires pkgrel bump")
        if name.endswith("-git"):
            # Ignore changes confined to the seed version and derived metadata.
            def normalized(path):
                return re.sub(r"^pkgver=.*$", "", path.read_text(), flags=re.M)
            if normalized(repo / "PKGBUILD") == normalized(source / "PKGBUILD") and all(
                (repo / p.name).is_file() and (repo / p.name).read_bytes() == p.read_bytes()
                for p in source.iterdir() if p.name not in ("PKGBUILD", ".SRCINFO")
            ):
                return False
    for path in source.iterdir():
        shutil.copyfile(path, repo / path.name)
        git("add", "--", path.name)
    if not git("diff", "--cached", "--name-only"):
        return False
    git("-c", "user.name=" + (env.get("AUTHOR") or "github-actions[bot]"),
        "-c", "user.email=" + (env.get("EMAIL") or "41898282+github-actions[bot]@users.noreply.github.com"),
        "commit", "-qm", f"Update {name} to {version(meta)}")
    return True


def validate_tree(repo, name):
    # Never follow an existing tracked symlink when overlaying prepared files.
    if any(p.is_symlink() or not p.is_file() for p in repo.iterdir() if p.name != ".git"):
        raise ValueError("Unexpected remote tree")
    data = fields((repo / ".SRCINFO").read_text())
    if data.get("pkgbase") != [name]:
        raise ValueError(name)
    return data


def push(repo, env):
    run("git", "push", "origin", "HEAD:refs/heads/master", cwd=repo, env=env)
    if run("git", "rev-parse", "HEAD", cwd=repo) != run(
        "git", "ls-remote", "origin", "refs/heads/master", cwd=repo, env=env
    ).split()[0]:
        raise RuntimeError("Remote verification failed")


if __name__ == "__main__":
    import shlex
    with tempfile.TemporaryDirectory() as temp:
        base = Path(temp)
        key = base / "key"
        secret = os.environ.pop("AUR_KEY")
        if not secret.strip():
            raise ValueError("Missing AUR key")
        key.write_text(secret.strip() + "\n")
        key.chmod(0o600)
        hosts = Path(__file__).with_name("known_hosts").resolve()
        ssh = shlex.join(["ssh", "-F", "/dev/null", "-i", str(key), "-oBatchMode=yes",
                          "-oIdentitiesOnly=yes", "-oStrictHostKeyChecking=yes", f"-oUserKnownHostsFile={hosts}"])
        env = dict(os.environ, GIT_SSH_COMMAND=ssh)
        pending = []
        for name in names(env["PACKAGES"]):
            if stage(name, Path(env["OUTPUT"]) / name, f"ssh://aur@aur.archlinux.org/{name}.git", base / name, env):
                pending.append(base / name)
        for repo in pending:
            push(repo, env)
