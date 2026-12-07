#!/usr/bin/env bash
set -euo pipefail

PLATFORM_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
QC_BIN="${PLATFORM_DIR}/bin/qc"

chmod +x "${QC_BIN}"
if [ -f "${PLATFORM_DIR}/vendor/checkpatch.pl" ]; then
    chmod +x "${PLATFORM_DIR}/vendor/checkpatch.pl"
fi

mkdir -p "${HOME}/.local/bin"
ln -sf "${QC_BIN}" "${HOME}/.local/bin/qc"
echo "[install] Linked ${HOME}/.local/bin/qc -> ${QC_BIN}"

if ! echo "${PATH}" | tr ':' '\n' | grep -qx "${HOME}/.local/bin"; then
    if [ -f "${HOME}/.bashrc" ] && ! grep -q '\.local/bin' "${HOME}/.bashrc"; then
        printf '\n# Quality Platform global CLI\nexport PATH="$HOME/.local/bin:$PATH"\n' >> "${HOME}/.bashrc"
        echo "[install] Added ~/.local/bin to ~/.bashrc (run: source ~/.bashrc)"
    fi
fi

echo "[install] Running environment check (qc doctor)..."
"${HOME}/.local/bin/qc" doctor
