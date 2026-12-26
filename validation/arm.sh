#!/usr/bin/env bash
# Import the signed distribution archive only on native ARM hosts.
set -euo pipefail
[[ $(uname -m) == aarch64 ]]
cd "$1"
curl -fLsS --retry 3 https://raw.githubusercontent.com/archlinuxarm/PKGBUILDs/master/core/archlinuxarm-keyring/archlinuxarm.gpg -o keys.gpg
echo '6ce771e853f04a38a5b533cb33e61f877b9b06b58b6db051eb8a15d737a2332f  keys.gpg' | sha256sum -c -
gpg --batch --dearmor < keys.gpg > trusted.gpg
url=https://fl.us.mirror.archlinuxarm.org/os/ArchLinuxARM-aarch64-latest.tar.gz
curl -fLsS --retry 3 "$url.sig" -o root.sig
curl -fLsS --retry 3 "$url" -o root.tar.gz
gpgv --status-fd 1 --keyring "$PWD/trusted.gpg" root.sig root.tar.gz | grep -F '[GNUPG:] VALIDSIG 68B3537F39A313B3E574D06777193F152BDBE6A6 '
"$2" import root.tar.gz "$3"
