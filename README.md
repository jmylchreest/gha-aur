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
release with published assets. For Git recipes use a separate call without a
tag. The original pkgver function should start with a cd into the source repo.
The generated recipe uses a self-contained [version resolver](https://github.com/jmylchreest/gha-extract-git-version/blob/ae488acb29a83b8d0e39d5ad534a98f782ff3377/resolve.sh).
Review the downloaded sources and changes before publication. Checksumming
downloads alone does not establish their provenance.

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
