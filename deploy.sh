#!/usr/bin/env bash
# Copia il progetto sul Raspberry ed esegue install.sh. Dal Mac:
#   ./deploy.sh utente@host            (es. ./deploy.sh pi@raspberrypi.local)
# Non tocca .env, tokens.json e state.json gia' presenti sul Pi.
set -euo pipefail

TARGET="${1:?Uso: ./deploy.sh utente@host [cartella remota]}"
REMOTE_DIR="${2:-nfc-echo}"
cd "$(dirname "$0")"

rsync -az --delete \
  --exclude '.git/' --exclude '.venv/' --exclude '__pycache__/' --exclude '.pytest_cache/' \
  --exclude '.env' --exclude 'tokens.json' --exclude 'state.json' --exclude '*.shortcut' \
  ./ "${TARGET}:${REMOTE_DIR}/"

ssh "$TARGET" "cd ${REMOTE_DIR} && ./install.sh"
