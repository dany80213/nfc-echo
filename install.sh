#!/usr/bin/env bash
# Installa o aggiorna NFC Echo sul Raspberry. Da eseguire sul Pi, nella cartella del progetto:
#   ./install.sh
# Crea il venv, installa le dipendenze, scrive le unita' systemd e (ri)avvia server e timer.
set -euo pipefail

DIR="$(cd "$(dirname "$0")" && pwd)"
USER_NAME="$(id -un)"
cd "$DIR"

python3 -m venv .venv
.venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q -r requirements.txt

if [ ! -f .env ]; then
  cp .env.example .env
  chmod 600 .env
  TOKEN="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
  sed -i "s|^API_TOKEN=.*|API_TOKEN=${TOKEN}|" .env
  echo "Creato .env: inserisci Client ID, Client Secret ed ECHO_NAME, poi riesegui ./install.sh"
  exit 0
fi

for unit in systemd/*.service systemd/*.timer; do
  sed -e "s|__USER__|${USER_NAME}|g" -e "s|__DIR__|${DIR}|g" "$unit" \
    | sudo tee "/etc/systemd/system/$(basename "$unit")" >/dev/null
done
sudo systemctl daemon-reload
sudo systemctl enable --now nfc-echo.service nfc-echo-check.timer
sudo systemctl restart nfc-echo.service

if [ ! -f tokens.json ]; then
  echo "Manca l'autorizzazione Spotify: esegui  .venv/bin/python authorize.py"
fi
sleep 2
systemctl is-active nfc-echo.service >/dev/null && echo "nfc-echo attivo."
curl -fsS "http://127.0.0.1:${PORT:-8765}/health" && echo
