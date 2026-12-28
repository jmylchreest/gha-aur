"""Cargo workspace preset for a single binary built from a Git branch."""
import re
from shlex import quote

from generate import CPUS, array, metadata_arrays

HELPER = "02e753e54d6c8b2fce4905083af46950d1a94aaf"
DIGEST = "9b23d77c6f20a07af22c419854b981388ade609d7da4ed496c264e61b2d272ab"


def cargo_git(pkg, repo, spec):
    allowed = {"build-system", "seed", "branch", "description", "architectures",
               "license", "depends", "optdepends", "provides", "conflicts", "pkgrel", "binary"}
    if spec.keys() - allowed or spec.get("build-system") != "cargo":
        raise ValueError("Expected a cargo Git package with supported options")
    if not re.fullmatch(r"[a-z0-9][a-z0-9._+-]*-git", pkg) or not re.fullmatch(
            r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo):
        raise ValueError("Invalid package or repository")
    name = pkg[:-4]
    binary = spec.get("binary", name)
    branch = spec.get("branch", "main")
    seed = spec["seed"]
    arch = spec.get("architectures", ["x86_64"])
    revision = spec.get("pkgrel", 1)
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]*", binary):
        raise ValueError("Invalid binary")
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_./-]*", branch):
        raise ValueError("Invalid branch")
    if not re.fullmatch(r"[0-9][a-zA-Z0-9.+_]*", seed) or type(revision) != int or revision < 1:
        raise ValueError("Invalid seed or pkgrel")
    if not arch or set(arch) - (CPUS.keys() - {"any"}):
        raise ValueError("Expected native architectures")
    if not spec["description"].strip() or "\n" in spec["description"]:
        raise ValueError("Invalid description")
    lines = ["# Maintainer: Project maintainers", f"pkgname={pkg}", f"pkgver={seed}",
             f"pkgrel={revision}", "pkgdesc=" + quote(spec["description"]), array("arch", arch),
             f"url=https://github.com/{repo}", array("license", [spec["license"]])]
    lines.extend(metadata_arrays(name, spec, ("depends", "optdepends")))
    lines.append(array("makedepends", ["cargo", "git"]))
    lines.extend(metadata_arrays(name, spec, ("provides", "conflicts")))
    return "\n".join(lines) + f'''
_helper={HELPER}
source=(
    "{name}::git+$url.git#branch={branch}"
    "git-version-$_helper.sh::https://raw.githubusercontent.com/jmylchreest/gha/$_helper/git-version.sh"
)
sha256sums=(
    'SKIP'
    '{DIGEST}'
)

# Cargo compiles C dependencies such as ring through the cc crate, which honours
# CFLAGS. makepkg adds its LTO flags to CFLAGS for the build functions only, and
# GCC then emits LTO-only objects that a linker without the GCC LTO plugin, such
# as rust-lld, cannot link. Keep machine code in the objects so the build links
# with any linker. Call this from build() and check(), where the flags are set.
_lto_objects() {{
    case "${{CFLAGS-}}" in
        *-flto*) export CFLAGS="$CFLAGS -ffat-lto-objects" ;;
    esac
}}

pkgver() {{
    source "$srcdir/git-version-$_helper.sh" || return 1
    arch_pkgver "$srcdir/{name}"
}}

prepare() {{
    cd "$srcdir/{name}"
    CARGO_NET_GIT_FETCH_WITH_CLI=true cargo fetch --locked
}}

build() {{
    cd "$srcdir/{name}"
    _lto_objects
    cargo build --frozen --release --bin {binary}
}}

check() {{
    cd "$srcdir/{name}"
    _lto_objects
    cargo test --frozen --release --workspace
}}

package() {{
    cd "$srcdir/{name}"
    install -Dm755 target/release/{binary} "$pkgdir/usr/bin/{binary}"
    install -Dm644 LICENSE "$pkgdir/usr/share/licenses/$pkgname/LICENSE"
    install -Dm644 README.md "$pkgdir/usr/share/doc/{name}/README.md"
}}
'''
