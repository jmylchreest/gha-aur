# Arch package preparation and AUR publication

One composite action with two modes. Run on Arch Linux with base-devel,
Python 3.11+, Git, curl and OpenSSH. See [the reusable workflow](https://github.com/jmylchreest/gha)
for job isolation and artifact transfer.

```yaml
- uses: jmylchreest/gha-aur@main
  with:
    packages: example example-bin
    tag: v1.2.3
```

Pin a reviewed commit in production. Check out the caller with full history.
The default prepare mode reads contrib/aur/**/PKGBUILD* with literal pkgname,
pkgver and SHA256 arrays. It supports a single package per base, GitHub HTTPS
sources, architecture-specific sources, local LICENSE and simple .install files.
Keep build and package functions in the project. Supply the tag of a stable
release with published assets. For Git recipes the action preserves the complete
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
- uses: jmylchreest/gha-aur@main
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
