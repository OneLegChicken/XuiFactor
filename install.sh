#!/usr/bin/env bash
set -euo pipefail

die() { echo "XuiFactor: $*" >&2; exit 1; }

as_root() {
    if (( EUID == 0 )); then
        "$@"
    else
        sudo -- "$@"
    fi
}

main() {
    [[ $(uname -s) == Linux ]] || die "Linux is required."
    if (( EUID != 0 )); then
        command -v sudo >/dev/null || die "Run as root or install sudo."
    fi
    case ${1:-install} in
        uninstall)
            local script=/usr/local/share/xui-factor/scripts/uninstall.sh
            [[ -f $script ]] || die "No XuiFactor uninstaller found at $script."
            as_root sh "$script"
            return
            ;;
        install) ;;
        *) die "Usage: bash install.sh [install|uninstall]" ;;
    esac

    local tool arch digest version=v0.7.0
    for tool in curl tar gzip sha256sum mktemp install; do
        command -v "$tool" >/dev/null || die "Missing required command: $tool"
    done
    case $(uname -m) in
        x86_64|amd64)
            arch=amd64
            digest=b8c37f06c0c9a75e1fa09f3b12700daba0bc7c71b7743d6ead9f84483ec63d00
            ;;
        aarch64|arm64)
            arch=arm64
            digest=a31e03bffee48704cb70372e9b824324b35da2378b2a1d3f7ba6cf1df6030551
            ;;
        *) die "Supported Linux architectures are amd64 and arm64." ;;
    esac

    local package="xui-factor_${version}_linux_${arch}"
    tmp=$(mktemp -d)
    trap 'rm -rf -- "$tmp"' EXIT
    echo "Downloading XuiFactor $version for Linux $arch..."
    curl -fsSL --retry 3 -o "$tmp/package.tar.gz" \
        "https://github.com/PdYrust/XuiFactor/releases/download/$version/$package.tar.gz"
    printf '%s  %s\n' "$digest" "$tmp/package.tar.gz" | sha256sum -c - || die "Archive verification failed."
    tar -xzf "$tmp/package.tar.gz" -C "$tmp"
    as_root sh "$tmp/$package/scripts/install.sh"
}

main "$@"
