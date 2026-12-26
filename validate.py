"""Validate prepared packages on a disposable Linux runner, without publishing credentials."""
import json
import os
import platform
import re
import secrets
import subprocess
import sys
import tempfile
from pathlib import Path

from common import names, validate

HERE = Path(__file__).resolve().parent / "validation"
RUNNERS = {"x86_64": "ubuntu-24.04", "aarch64": "ubuntu-24.04-arm"}


def metadata(root):
    result = {}
    for path in sorted(root.iterdir()):
        if names(path.name) != [path.name] or not path.is_dir():
            raise ValueError(f"Invalid package directory {path}")
        result[path.name] = validate(path, path.name)
    if not result:
        raise ValueError("Empty package set")
    return result


def values(meta, arch, keys):
    return [v for k in keys for suffix in ("", "_" + arch) for v in meta.get(k + suffix, [])]


def dependencies(meta, arch):
    deps = values(meta, arch, ("depends", "makedepends", "checkdepends"))
    if any(not re.fullmatch(r"[a-z0-9@_+.][a-z0-9@_+.:-]*(?:[<>=]+[^\s/]+)?", d) for d in deps):
        raise ValueError(f"Invalid dependencies {deps}")
    return deps


def base(dep):
    return re.split("[<>=]", dep, maxsplit=1)[0]


def plan(all_meta, arch):
    if arch not in RUNNERS:
        raise ValueError(arch)
    providers = {}
    for name, meta in all_meta.items():
        for dep in values(meta, arch, ("provides",)):
            providers.setdefault(base(dep), []).append(name)
    chosen = {n for n, m in all_meta.items() if {arch, "any"}.intersection(m["arch"])}
    graph = {}
    for n in sorted(chosen):
        graph[n] = []
        for dep in dependencies(all_meta[n], arch):
            key = base(dep)
            choices = [key] if key in all_meta else providers.get(key, [])
            if not choices or n in choices:
                continue
            eligible = [p for p in choices if p in chosen]
            if len(eligible) > 1 and key + "-bin" not in eligible:
                raise ValueError(f"Ambiguous providers for {dep}: {eligible}")
            graph[n].append(key + "-bin" if key + "-bin" in eligible else (eligible or choices)[0])
    # An 'any' metapackage may require binaries only built for one architecture.
    while True:
        missing = {n for n in chosen if not set(graph[n]) <= chosen}
        if not missing:
            break
        for n in missing:
            if "any" not in all_meta[n]["arch"]:
                raise ValueError(f"Missing sibling on {arch}: {n}")
            print(f"Skipping {n} on {arch}: unavailable sibling", file=sys.stderr)
        chosen -= missing
    ordered = {}
    while chosen:
        ready = sorted(n for n in chosen if set(graph[n]) <= ordered.keys())
        if not ready:
            raise ValueError(f"Dependency cycle: {sorted(chosen)}")
        for n in ready:
            ordered[n] = list(dict.fromkeys(p for dep in graph[n] for p in [*ordered[dep], dep]))
            chosen.remove(n)
    return ordered


def matrix(meta, selection):
    targets = list(RUNNERS) if selection == "auto" else selection.replace(",", " ").split()
    if not targets or not set(targets) <= RUNNERS.keys():
        raise ValueError("Expected auto, x86_64 or aarch64")
    if selection == "auto" and any(not set(m["arch"]) & {"any", *RUNNERS} for m in meta.values()):
        raise ValueError("Package has no supported architecture")
    jobs = [{"arch": a, "runner": RUNNERS[a]} for a in dict.fromkeys(targets) if plan(meta, a)]
    if not jobs:
        raise ValueError("No applicable packages")
    return {"include": jobs}


def variants(meta, built, name, arch):
    # A bundled Git package can also conflict with optional plugins. Those
    # plugins require their own base package, so they are not swap targets.
    family = re.sub(r"-(bin|git)$", "", name)
    options = {family, family + "-bin", family + "-git"} - {name}
    conflicts = set(map(base, values(meta[name], arch, ("conflicts",))))
    return sorted(other for other in built & options & conflicts
                  if name in set(map(base, values(meta[other], arch, ("conflicts",)))))


def smoke_tests(smoke):
    if not isinstance(smoke, dict):
        raise ValueError("Expected smoke-tests mapping")
    for n, argv in smoke.items():
        if names(n) != [n] or not isinstance(argv, list) or not argv or not all(isinstance(s, str) for s in argv):
            raise ValueError(f"Expected argument list for {n}")
        if not re.fullmatch(r"/usr/bin/[A-Za-z0-9_][A-Za-z0-9_+.-]*", argv[0]):
            raise ValueError("Smoke tests require an absolute /usr/bin executable")
    return smoke


def upgrades(spec, meta):
    refs = json.loads(spec)
    if not isinstance(refs, dict) or set(refs) - meta.keys():
        raise ValueError("Expected a mapping of prepared package names to AUR commits")
    for ref in refs.values():
        if not isinstance(ref, str) or not re.fullmatch(r"HEAD|[0-9a-f]{40}", ref):
            raise ValueError("Expected HEAD or a full AUR commit SHA")
    return refs


def aur_recipe(folder, name, ref):
    # Fetch only the specified package, without inheriting hooks or credentials.
    path = folder / name
    call("git", "init", "-q", path)
    call("git", "-C", path, "fetch", "--depth=1",
         f"https://aur.archlinux.org/{name}.git", ref)
    call("git", "-C", path, "checkout", "--detach", "FETCH_HEAD")
    import shutil
    shutil.rmtree(path / ".git")
    return path


def call(*args):
    subprocess.run(args, check=True)


def bootstrap(engine, prefix, arch):
    options = []
    if arch == "aarch64":
        with tempfile.TemporaryDirectory() as tmp:
            call("bash", HERE / "arm.sh", tmp, engine, prefix + "-arm")
        options = ["--build-arg", "BASE=" + prefix + "-arm"]
    for target in ("runtime", "build"):
        call(engine, "build", *options, "--target", target, "-t", prefix + "-" + target,
             "-f", HERE / "Containerfile", HERE)


def run(root, level, arch, smoke, baseline, engine="docker", images=None):
    if level not in ("build", "full") or platform.machine() != arch:
        raise ValueError("Require build/full and native runner architecture")
    meta = metadata(root)
    graph = plan(meta, arch)
    if not graph:
        raise ValueError("Empty selection")
    smoke_tests(smoke)
    refs = upgrades(baseline or "{}", meta)
    if set(smoke) - meta.keys():
        raise ValueError("Unknown smoke test package")
    prefix = "localhost/archqa-" + secrets.token_hex(6)
    images = images or prefix
    volumes = {}
    errors = []

    def container(mode, name, mounts, *args):
        opts = ["-v", f"{HERE}/check.sh:/check:ro"]
        for i, dep in enumerate(graph[name]):
            opts.extend(["-v", f"{volumes[dep]}:/siblings/{i}:ro"])
        for src, dest in mounts:
            opts.extend(["-v", f"{src}:/{dest}"])
        image = images + ("-build" if mode == "build" else "-runtime")
        call(engine, "run", "--rm", "--pull=never", *opts, image, "bash", "/check", mode, name, *args)

    def build(name, path, key):
        info = validate(path, name)
        vol = prefix.split("/")[1] + "-" + str(len(volumes))
        call(engine, "volume", "create", vol)
        volumes[key] = vol
        container("build", name, [(path.resolve(), "recipe:ro"), (vol, "output")],
                  *dependencies(info, arch))

    try:
        if images == prefix:
            bootstrap(engine, prefix, arch)
        built = set()
        for n in graph:
            print(f"Building {n} on {arch}", flush=True)
            if not set(graph[n]) <= built:
                errors.append(n + " missing sibling")
                continue
            try:
                build(n, root / n, n)
                built.add(n)
            except subprocess.CalledProcessError:
                errors.append(n + " build")
        if level == "full":
            for n in sorted(built):
                candidate = [(volumes[n], "candidate:ro")]
                tests = smoke.get(n, [])
                try:
                    print(f"Installing {n}", flush=True)
                    container("install", n, candidate, *tests)
                    if n in refs:
                        with tempfile.TemporaryDirectory() as tmp:
                            previous = aur_recipe(Path(tmp), n, refs[n])
                            build(n, previous, (n, "previous"))
                        container("install", n, candidate + [(volumes[n, "previous"], "previous:ro")], *tests)
                    for other in variants(meta, built, n, arch):
                        print(f"Switching {other} to {n}", flush=True)
                        container("install", n, candidate + [(volumes[other], "other:ro")], other, *tests)
                except subprocess.CalledProcessError:
                    errors.append(n + " installation")
        summary = os.getenv("GITHUB_STEP_SUMMARY")
        if summary:
            with open(summary, "a") as out:
                print(f"### Arch {level} validation on {arch}\n", file=out)
                print("| Package | Result | Smoke | AUR baseline | Switches |", file=out)
                print("|---|---|---|---|---|", file=out)
                for name in graph:
                    problem = next((e for e in errors if e.startswith(name + " ")), None)
                    status = "Failed " + problem.split(" ", 1)[1] if problem else "Passed"
                    count = len(variants(meta, built, name, arch)) if level == "full" else 0
                    print(f"| {name} | {status} | {'Configured' if level == 'full' and name in smoke else '-'} "
                          f"| {refs.get(name, '-')} | {count if not problem else '-'} |", file=out)
                print("\nSee the job log for advisory namcap diagnostics.", file=out)
        if errors:
            raise RuntimeError("Validation failed: " + ", ".join(errors))
    finally:
        for volume in volumes.values():
            subprocess.run([engine, "volume", "rm", volume], check=False)
        if images == prefix:
            for suffix in (["build", "runtime", "arm"] if arch == "aarch64" else ["build", "runtime"]):
                subprocess.run([engine, "image", "rm", prefix + "-" + suffix], check=False)


if __name__ == "__main__":
    root = Path(os.environ["OUTPUT"])
    level = os.environ["VALIDATE"]
    if level not in ("metadata", "build", "full"):
        raise ValueError("Expected metadata, build or full")
    if os.environ["MODE"] == "plan":
        from generate import configuration
        config = configuration(Path("contrib/aur"))
        tests = smoke_tests(config.get("smoke-tests", {}))
        if os.environ.get("BASELINE"):
            if level != "full":
                raise ValueError("Upgrade tests require full validation")
            upgrades(os.environ["BASELINE"], metadata(root))
        with open(os.environ["GITHUB_OUTPUT"], "a") as out:
            print("matrix=" + json.dumps(matrix(metadata(root), os.environ["ARCHITECTURES"])), file=out)
            print("smoke=" + json.dumps(tests), file=out)
    else:
        baseline = os.environ.get("BASELINE")
        run(root, level, os.environ["ARCHITECTURES"], json.loads(os.environ["SMOKE"]),
            baseline)
