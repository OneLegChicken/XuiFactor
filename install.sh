#!/usr/bin/env bash
# Only the shortcut below should affect the calling shell.
bash -s -- "$@" <<'XUI_FACTOR_INSTALLER'
set -euo pipefail

die() { echo "XuiFactor: $*" >&2; exit 1; }

as_root() {
    if (( EUID == 0 )); then
        "$@"
    else
        sudo -- "$@"
    fi
}

configure_shortcut() {
    local rc="$HOME/.bashrc"
    local marker='# XuiFactor managed shortcut'
    if [[ $1 == uninstall ]]; then
        if [[ -f $rc ]] && grep -Fq "$marker" "$rc"; then
            sed -i --follow-symlinks '/^if .*; fi # XuiFactor managed shortcut$/d' "$rc"
        fi
        return 0
    fi
    [[ /usr/local/bin/factor -ef /usr/local/bin/xui-factor ]] ||
        die "Shortcut conflict at /usr/local/bin/factor. Use /usr/local/bin/xui-factor."
    if [[ ! -f $rc ]] || ! grep -Fq "$marker" "$rc"; then
        printf '\n%s\n' 'if [[ -x /usr/local/bin/factor && /usr/local/bin/factor -ef /usr/local/bin/xui-factor ]]; then alias factor=/usr/local/bin/factor; fi # XuiFactor managed shortcut' >> "$rc"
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
            configure_shortcut uninstall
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
    configure_shortcut install
}

main "$@"
XUI_FACTOR_INSTALLER

case $? in
    0) ;;
    *) return 1 2>/dev/null || exit 1 ;;
esac
if [[ ${BASH_SOURCE[0]} != "$0" ]]; then
    if [[ ${1:-install} == uninstall ]]; then
        if [[ ${BASH_ALIASES[factor]-} == /usr/local/bin/factor ]]; then
            unalias factor
        fi
        hash -d factor 2>/dev/null || true
    else
        alias factor=/usr/local/bin/factor
    fi
fi
