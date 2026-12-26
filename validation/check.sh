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
siblings=(/siblings/*/package.pkg.tar*)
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
    for pkg in ./*.pkg.tar ./*.pkg.tar.*; do
        [[ $pkg != *.sig ]] || continue
        if [[ $(pacman -Qp "$pkg" | cut -d' ' -f1) == "$name" ]]; then
            artifact=/output/package.pkg.tar${pkg##*.pkg.tar}
            cp "$pkg" "$artifact"
            break
        fi
    done
    test -s "${artifact:?No matching archive}"
    pacman -Qp "$artifact"
    arch=$(bsdtar -xOf "$artifact" .PKGINFO | sed -n 's/^arch = //p')
    [[ $arch == any || $arch == "$(uname -m)" ]] || { echo "Unexpected package arch $arch"; exit 1; }
    # Keep lint dependencies out of the build environment until makepkg finishes.
    pacman -S --needed --noconfirm namcap
    runuser -u builder -- namcap PKGBUILD "$artifact" | tee /lint
    echo "namcap $name: $(grep -c ' E: ' /lint || :) errors, $(grep -c ' W: ' /lint || :) warnings (advisory)"
    exit
fi
[[ $mode == install ]]
candidate=(/candidate/package.pkg.tar*)
previous=(/previous/package.pkg.tar*)
other=(/other/package.pkg.tar*)
pkg=${candidate[0]}
if (( ${#previous[@]} )); then
    install_local "${previous[0]}"
    old=$(pacman -Q "$name" | cut -d' ' -f2)
    new=$(pacman -Qp "$pkg" | cut -d' ' -f2)
    case $(vercmp "$new" "$old") in
        -1) echo "Downgrade: $old to $new" >&2; exit 1 ;;
        0) echo "Same-version reinstall $old" ;;
        1) echo "Upgrade $old to $new" ;;
    esac
elif (( ${#other[@]} )); then
    install_local "${other[0]}"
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
    [[ -f $file && ! -L $file && ( -x $file || $file == *.so || $file == *.so.* ) ]] || continue
    if [[ $(head -c4 "$file" | od -An -tx1 | tr -d ' ') == 7f454c46 ]]; then
        machine=$(od -An -j18 -N2 -tu2 "$file" | tr -d ' ')
        case "$(uname -m):$machine" in
            x86_64:62|aarch64:183) ;;
            *) echo "Unexpected ELF architecture in $file ($machine)"; exit 1 ;;
        esac
        libs=$(runuser -u builder -- ldd "$file" 2>&1 || :)
        if [[ $libs == *'not found'* ]]; then echo "$file: $libs"; exit 1; fi
    fi
done < /files
if (( $# )); then
    grep -Fxq -- "$1" /files || { echo "Smoke executable does not belong to $name"; exit 1; }
    runuser -u builder -- timeout 30 "$@"
fi
pacman -R --noconfirm "$name"
while read -r file; do
    [[ $file == */ || ( ! -e $file && ! -L $file ) ]] || { echo "Leftover $file"; exit 1; }
done < /files
