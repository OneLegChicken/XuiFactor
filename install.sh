#!/usr/bin/env bash
# Use the release installer with the checksums of the actual published archives.
_xui_factor_release() {
    local script
    script=$(curl -fsSL --retry 3 https://github.com/OneLegChicken/XuiFactor/releases/download/v0.7.1/install.sh) || return 1
    [[ -n $script ]] || return 1
    source <(printf '%s\n' "$script") "$@"
}
if _xui_factor_release "$@"; then
    unset -f _xui_factor_release
else
    unset -f _xui_factor_release
    return 1 2>/dev/null || exit 1
fi
