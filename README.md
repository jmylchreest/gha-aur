# Arch package preparation and AUR publication

Use `@v1` to follow compatible updates or `@v1.0.0` for the first release. For reproducible publishing, pin the reviewed commit SHA.

The composite action supports prepare, attachments, publish and release modes. Run on Arch Linux with base-devel,
Python 3.11+, Git, curl and OpenSSH. See [the reusable workflow](https://github.com/jmylchreest/gha)
for job isolation and artifact transfer.

```yaml
- uses: jmylchreest/gha-aur@v1
  with:
    packages: example example-bin
    tag: v1.2.3
```

Pin a reviewed commit in production. Check out the caller with full history.
The default prepare mode reads contrib/aur/**/PKGBUILD* with literal pkgname,
pkgver and SHA256 arrays. It supports a single package per base, GitHub HTTPS
sources, architecture-specific sources, local LICENSE and simple .install files.
Keep build and package functions in the project. Supply the tag of a stable
release with published assets. For handwritten Git recipes the action preserves the complete
PKGBUILD byte for byte, including the seed, pkgver function and checksums.
Provide a usable recipe with literal values. No specific helper, cd line or
version format is required. An optional [pinned Bash helper](https://github.com/jmylchreest/gha#git-version-helper)
can be included through the normal source and sha256sums arrays.

Set check-pkgver to `sources` to fetch and verify sources and run pkgver()
in a disposable copy using makepkg --nobuild --nodeps --noprepare.
Use `prepare` when pkgver() depends on prepare(). Make the required tools
available first. Neither probe compiles or installs the package. Both reject
a missing or failing function, bad checksums and invalid version output.
The default `off` only checks shell syntax and metadata and warns about a
missing function. These checks execute recipe code, so use a keyless job.

Transfer only aur-ready (include hidden .SRCINFO files) to a fresh trusted job
without the source checkout. Never give preparation steps the SSH key.

```yaml
- uses: jmylchreest/gha-aur@v1
  with:
    mode: publish
    packages: example example-bin
    tag: v1.2.3
    ssh-key: ${{ secrets.AUR_KEY }}
```

Both modes accept directory (default aur-ready). Set author and email to
override the bot identity. Publish accepts an explicit list of owned packages.
It checks the pinned SSH host, stages all packages before pushing and verifies
each remote commit. A partial push can be retried. Stable recipe revisions
need a pkgrel increase. Existing releases with changed hashes are rejected.
Run python test.py to exercise the publisher using a disposable local remote.

## Generate binary packages

For a conventional x86_64 release, no PKGBUILD is required. The following
prepares example-bin in the owner/example repository.

```yaml
- uses: jmylchreest/gha-aur@v1
  with:
    recipe: generate
    tag: v1.2.3
    description: Command line client for Example
    license: MIT
```

This expects example_1.2.3_linux_amd64.tar.gz containing example, LICENSE
and README.md. The default package provides example at its package version and conflicts with example.
Review dependencies and the generated files before publishing. The standalone
action calculates hashes. The reusable workflow also verifies GitHub release
digests. Always give publish an explicit packages allowlist.

Use the default `recipe: auto` with an explicit packages list to mix generated
packages and handwritten recipes. Only names declared under packages in
`contrib/aur/packages.toml` use generation. A duplicate handwritten recipe
fails validation. Select `existing` or `template` to bypass generation and
select files without or with the .template suffix respectively. The normal
release version and checksum updates still apply. Git recipes stay verbatim.

```toml
[defaults]
license = "MIT"
architectures = ["aarch64", "x86_64"]

[packages.example-bin]
description = "Example daemon and CLI"
binaries = ["example", "examplectl"]
services = ["contrib/example.service"]
depends = ["glibc"]
sbom = true
```

Alternatively use config-file for TOML or YAML, or config for inline YAML.
YAML requires python-yaml. Both formats use defaults and packages mappings.
Per-package values replace defaults. The description and license action
inputs take precedence across all generated packages.

* `archive` defaults to `{name}_{version}_linux_{cpu}.tar.gz`. The name
  excludes -bin. The arch token is x86_64, aarch64 or any. The cpu token
  is amd64, arm64 or any. Each tarball is checked for the specified files
  at its top level and inside a directory named after the archive without
  its extension. Exactly one layout must match. Set `root: ""` to force
  a flat layout or specify a directory such as `root: "dist-{arch}"`.
  Architectures can have different roots with the same relative files.
* binaries lists archive paths installed under usr/bin. Use an empty list
  for data packages. files maps archive paths to destinations under usr/
  or etc/. services lists system units. sysusers holds literal sysusers.d text.
* Set readme or license-file to false to omit those archive files. doc-name
  and license-name override their package directories. local-license uses
  the checkout LICENSE. sbom adds a sibling _sbom.spdx.json for a .tar.gz.
* Instead of archive, raw maps release filenames to executable names.
  downloads maps extra release files to destinations. Prefix a key with
  repo/ for a file from the tagged repository. File mappings use mode 0644.
* Set pkgrel for packaging revisions. depends, optdepends, provides,
  conflicts, replaces, options and backup accept arrays of strings.
  Use {version} and {name} in dependency declarations.
* For complex build steps or installation hooks supply your own PKGBUILD.
  Preparation validates archive members and metadata. It does not build
  packages or infer runtime dependencies.

For GitHub release attachments before publication use `mode: attachments`
with tag, assets (local directory) and directory (output). This renders
all configured generated binary packages with Python 3.11+ using local assets only.
Use prepare after release to generate .SRCINFO and verify downloads on Arch.

Use `mode: release` in a separate Ubuntu job with gh, GH_TOKEN and contents
write permission. Download the prepared artifact without checking out the
application. Supply packages and tag. Each package gets a .PKGBUILD asset.
Packages with local files also get a .aur.tar.xz bundle. Existing matching
assets are skipped and different or unverifiable assets stop publication.
The reusable workflow enables this by default for stable publication.

## Package relationships

Both generators strip the final -bin or -git to get the base name. Each
variant provides the base at `$pkgver` and conflicts with the base. If both
variants are listed under `config.packages`, they also conflict with each
other, even when a job selects just one. Handwritten packages are outside
that lookup. Declare their conflicts explicitly where needed.

| Configured package | Default provides | Default conflicts |
| --- | --- | --- |
| example-bin | example=$pkgver | example, example-git |
| example-git | example=$pkgver | example, example-bin |

Set `provides` or `conflicts` on a package or in defaults to replace that
list. An empty list omits the field. Use `{name}` for the base and
`{version}` for the version resolved by makepkg. For example, to preserve
unversioned provides when moving an existing binary recipe to this version,
use the following inline config.

```yaml
config: |
  defaults:
    license: MIT
    provides: ['{name}']
  packages:
    example-bin:
      description: Command line client for Example
      conflicts: [example, example-git]
```

Earlier binary recipes provided the unversioned base by default. Earlier
Cargo Git recipes always conflicted with the binary variant. Review both
fields in the preview's .SRCINFO when upgrading.

## Generate a Cargo Git package

Use this preset for a Cargo workspace with a committed Cargo.lock, one CLI
binary, LICENSE and README.md at the root. No tag is required for Git-only
preparation. The seed is initial metadata. A SHA-pinned, checksummed
[version helper](https://github.com/jmylchreest/gha/blob/02e753e54d6c8b2fce4905083af46950d1a94aaf/git-version.sh)
calculates pkgver from the checkout. The preset fetches locked dependencies,
builds the release binary offline and runs the frozen workspace tests. When
makepkg enables LTO, `build()` and `check()` append `-ffat-lto-objects` to
`CFLAGS`, so C dependencies such as ring keep machine code in their objects and
link with any linker.

```toml
[defaults]
description = "Command line client for Example"
license = "MIT"

[packages.example-bin]

[packages.example-git]
build-system = "cargo"
seed = "1.2.3"
architectures = ["x86_64", "aarch64"]
```

The Git branch defaults to main and binary defaults to the package name
without -git. Override branch, binary, depends, optdepends, provides, conflicts or
pkgrel as needed. For custom versioning, multiple executables or additional
installation steps, remove that package's table and supply its PKGBUILD.

## Inline configuration

Pass the YAML block directly in the action or reusable workflow.

```yaml
with:
  packages: example-bin example-git
  tag: v1.2.3
  config: |
    defaults:
      license: MIT
      description: Command line client for Example
    packages:
      example-bin: {}
      example-git:
        build-system: cargo
        seed: "1.2.3"
```

For a preview and a stable job in the same workflow, put `&recipes` before
the block marker in the stable job (`config: &recipes |`) and reuse it
with `config: *recipes` in the preview. Share the package list in the same
way. See the [complete workflow example](https://github.com/jmylchreest/gha#one-configuration-for-publishing-and-preview).

The reusable workflow can omit `tag` for previews. It resolves the latest
stable GitHub release for binary and source packages, then checks the asset
digests. The standalone action still needs an explicit tag for release
packages. Git-only previews require no release.

For ordinary stable releases the workflow prepares recipes after the
assets are available and attaches the verified files automatically. No
separate attachments step or config-file selector is needed.

If a local tool or pre-release build needs to read the same configuration,
`config-file: .github/workflows/aur.yml#jobs.stable.with.config` selects
the literal block from that job. Adjust the path to match your workflow.
The action reads YAML without evaluating GitHub expressions. Install
PyYAML for standalone YAML inputs. The reusable workflow includes it.

## Native package validation

Use the [reusable workflow](https://github.com/jmylchreest/gha) for the normal
preview and publication flow. The following inputs require a revision containing
validation support. The original v1.0.0 release predates this feature.

| Workflow input | Behaviour |
|---|---|
| `validate: metadata` | Default. Prepare the recipes and check release digests. |
| `validate: build` | Also run makepkg including check() as a non-root user and print namcap diagnostics. |
| `validate: full` | Also install, verify files, check ELF architecture and shared libraries, run configured smoke tests, switch variants and uninstall. |
| `architectures: auto` | Plan native x86_64 and aarch64 jobs from the prepared .SRCINFO files. Narrow this to one architecture or a space-separated list. |
| `upgrade-from` | Optional JSON mapping of package names to earlier AUR commit SHAs or HEAD for full validation. |

For example, add these lines to the reusable workflow's `with` block to test a
historical upgrade without publishing. Supply the previous commit from the AUR
package repository, independent of the application tag.

```yaml
validate: full
architectures: auto
upgrade-from: '{"recursh-bin":"4b53c680b72e0db09803389d3c9fb2d1da3d4154"}'
```

Place smoke commands alongside `defaults` and `packages` in the same inline
configuration. Each command runs as an ordinary user with a 30-second timeout.
Supply an argument list with an executable installed by the package. The runner
does not interpolate a shell command.

```yaml
smoke-tests:
  recursh-bin: [/usr/bin/recursh, --help]
  recursh-git: [/usr/bin/recursh, --help]
```

The standalone action exposes `mode: plan` on the preparation runner with
Python and PyYAML. It returns `matrix` and `smoke-tests` JSON outputs.
Use `mode: validate` on each native Linux runner with Docker, Python 3.11+,
Git, curl and GnuPG. Pass the single architecture as `architectures`, the
prepared directory as `directory`, and the smoke JSON as `smoke-tests`.
Use ephemeral runners without secrets. Recipes and installation scripts
execute inside containers. Only use trusted sources and reviewed AUR baselines.

Each package gets a fresh build container based on an updated Arch base plus
base-devel and its declared dependencies. Runtime checks start from a separate
root without the build tools added by validation. ARM uses the signed Arch Linux
ARM generic distribution and its own repositories. The ARM image disables the
nested pacman filesystem sandbox because Docker blocks its Landlock setup.
Package signature verification stays enabled. These are container tests.
Boot, hardware access, PAM sessions, actual desktop rendering and systemd service
startup require separate tests.

Include all sibling recipes in the prepared set. Exact package names take
priority, followed by a matching binary provider. Cycles and ambiguous choices
fail planning. An any metapackage whose required siblings are unavailable on
one architecture is omitted there. Packages declaring mutual conflicts within
one family (base, -bin and -git) are switched in both directions. A baseline
is built only for packages listed in `upgrade-from`. Equal versions are reported
as reinstalls and downgrades fail. Git recipes follow the source ref specified
in the recipe, so historical recipe commits alone do not freeze upstream Git.

A failed build, missing library, failed smoke command or installation error
blocks publication when validation is requested. Namcap messages are advisory.
Inspect them even on successful jobs. The tested archives stay on the runner.
The normal publication flow still uses the prepared recipes.
