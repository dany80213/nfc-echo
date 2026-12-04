"""Controllo giornaliero dell'autorizzazione Spotify (eseguito da un timer systemd).

- Prova a rinnovare il token: cosi' si accorge subito di una revoca.
- Se mancano meno di AUTH_WARN_DAYS giorni alla scadenza (o il token non e'
  piu' valido) manda un avviso su Telegram, se TELEGRAM_BOT_TOKEN e
  TELEGRAM_CHAT_ID sono impostati in .env. Altrimenti scrive solo nel log.

Uscita: 0 = tutto ok, 1 = in scadenza, 2 = autorizzazione non valida.
"""

from __future__ import annotations

import sys

import requests

import spotify_auth as sa


def notify(text: str) -> None:
    print(text)
    bot = sa.env("TELEGRAM_BOT_TOKEN", required=False)
    chat = sa.env("TELEGRAM_CHAT_ID", required=False)
    if not (bot and chat):
        return
    try:
        resp = requests.post(
            f"https://api.telegram.org/bot{bot}/sendMessage",
            json={"chat_id": chat, "text": text},
            timeout=10,
        )
        if resp.status_code != 200:
            print(f"Telegram ha risposto {resp.status_code}", file=sys.stderr)
    except requests.RequestException as exc:
        print(f"Invio Telegram fallito: {exc}", file=sys.stderr)


def main() -> int:
    try:
        sa.refresh()
        status = sa.auth_status()
    except (sa.AuthError, sa.ConfigError) as exc:
        notify(f"NFC Echo: autorizzazione Spotify non valida. {exc}")
        return 2

    days = status["days_left"]
    if days is None:
        print("Data di autorizzazione sconosciuta: riesegui authorize.py per registrarla")
        return 0
    if status["warn"]:
        when = "oggi" if days <= 0 else f"tra {days} giorni ({status['expires_on']})"
        notify(
            f"NFC Echo: l'autorizzazione Spotify scade {when}. "
            "Sul Raspberry: cd ~/nfc-echo && .venv/bin/python authorize.py"
        )
        return 1
    print(f"Autorizzazione valida ancora {days} giorni (fino al {status['expires_on']})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
