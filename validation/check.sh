#!/usr/bin/env bash
# This script only runs inside disposable roots. Never source a PKGBUILD as root.
set -euo pipefail
mode=$1 name=$2
shift 2
export LC_ALL=C.UTF-8
cd /home/builder
install_local() {
    pacman -U --noconfirm "$@"
}
shopt -s nullglob
siblings=(/siblings/*/package.pkg.tar.zst)
if (( ${#siblings[@]} )); then install_local "${siblings[@]}"; fi
if [[ $mode == build ]]; then
    cp -R /recipe/. .
    chown -R builder:builder .
    if (( $# )); then
        mapfile -t missing < <(pacman -T "$@" || :)
        if (( ${#missing[@]} )); then
            pacman -S --needed --noconfirm -- "${missing[@]}"
        fi
    fi
    runuser -u builder -- makepkg --check --noconfirm
    for pkg in ./*.pkg.tar.zst; do
        if [[ $(pacman -Qp "$pkg" | cut -d' ' -f1) == "$name" ]]; then
            cp "$pkg" /output/package.pkg.tar.zst
            break
        fi
    done
    test -s /output/package.pkg.tar.zst
    pacman -Qp /output/package.pkg.tar.zst
    # Keep lint dependencies out of the build environment until makepkg finishes.
    pacman -S --needed --noconfirm namcap
    runuser -u builder -- namcap PKGBUILD /output/package.pkg.tar.zst
    exit
fi
[[ $mode == install ]]
pkg=/candidate/package.pkg.tar.zst
if [[ -f /previous/package.pkg.tar.zst ]]; then
    install_local /previous/package.pkg.tar.zst
    old=$(pacman -Q "$name" | cut -d' ' -f2)
    new=$(pacman -Qp "$pkg" | cut -d' ' -f2)
    case $(vercmp "$new" "$old") in
        -1) echo "Downgrade: $old to $new" >&2; exit 1 ;;
        0) echo "Same-version reinstall $old" ;;
        1) echo "Upgrade $old to $new" ;;
    esac
elif [[ -f /other/package.pkg.tar.zst ]]; then
    install_local /other/package.pkg.tar.zst
    # pacman asks whether to remove the conflicting variant.
    pacman -U --ask 4 --noconfirm "$pkg"
    pacman -Qq > /installed
    if grep -Fxq -- "$1" /installed; then echo "Conflicting variant still installed"; exit 1; fi
    shift
    mode=switched
fi
if [[ $mode != switched ]]; then install_local "$pkg"; fi
pacman -Qk "$name"
pacman -Qql "$name" > /files
while read -r file; do
    [[ -f $file && -x $file && ! -L $file ]] || continue
    if [[ $(head -c4 "$file" | od -An -tx1 | tr -d ' ') == 7f454c46 ]]; then
        libs=$(runuser -u builder -- ldd "$file" 2>&1 || :)
        if [[ $libs == *'not found'* ]]; then echo "$file: $libs"; exit 1; fi
    fi
done < /files
if (( $# )); then runuser -u builder -- timeout 30 "$@"; fi
pacman -R --noconfirm "$name"
while read -r file; do
    [[ $file == */ || ( ! -e $file && ! -L $file ) ]] || { echo "Leftover $file"; exit 1; }
done < /files
