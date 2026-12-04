"""Test del passo 2: verifica che l'API Spotify veda (e controlli) l'Echo.

    python list_devices.py          # elenca i dispositivi e lo stato del player
    python list_devices.py --prova  # in piu' sposta la riproduzione sull'Echo
"""

from __future__ import annotations

import sys

import requests

import spotify_auth as sa

API = "https://api.spotify.com/v1"


def call(method: str, path: str, **kwargs) -> requests.Response:
    """Chiamata all'API con un solo nuovo tentativo se il token e' scaduto."""
    for attempt in range(2):
        token = sa.get_access_token(force_refresh=attempt > 0)
        resp = requests.request(
            method,
            f"{API}{path}",
            headers={"Authorization": f"Bearer {token}"},
            timeout=10,
            **kwargs,
        )
        if resp.status_code != 401:
            return resp
    return resp


def explain(resp: requests.Response) -> str:
    try:
        body = resp.json()
        err = body.get("error", body)
        msg = err.get("message", "") if isinstance(err, dict) else str(err)
        reason = (err.get("reason") if isinstance(err, dict) else None) or body.get("reason", "")
    except ValueError:
        msg, reason = resp.text[:200], ""
    hints = {
        401: "token non valido: riesegui authorize.py",
        403: "account non Premium, oppure non aggiunto in User Management nella dashboard",
        404: "nessun dispositivo attivo / dispositivo non trovato",
        429: f"troppe richieste, riprova tra {resp.headers.get('Retry-After', '?')} s",
    }
    hint = hints.get(resp.status_code, "")
    return f"HTTP {resp.status_code} {reason} {msg} -> {hint}".strip()


def main() -> None:
    prova = "--prova" in sys.argv[1:]
    echo_name = sa.env("ECHO_NAME", required=False).casefold()

    try:
        resp = call("GET", "/me/player/devices")
    except (sa.AuthError, sa.ConfigError) as exc:
        sys.exit(f"Errore: {exc}")
    if resp.status_code != 200:
        sys.exit(f"Elenco dispositivi fallito: {explain(resp)}")

    devices = resp.json().get("devices", [])
    if not devices:
        print("L'API non vede nessun dispositivo. Apri Spotify sul telefono e riprova.")
    else:
        print(f"{'NOME':30} {'TIPO':12} {'ATTIVO':7} {'BLOCCATO':9} ID")
        for d in devices:
            print(
                f"{d['name'][:30]:30} {d['type']:12} "
                f"{'si' if d['is_active'] else 'no':7} "
                f"{'SI' if d['is_restricted'] else 'no':9} {d.get('id')}"
            )

    echo = next((d for d in devices if d["name"].casefold() == echo_name), None)
    print()
    if not echo_name:
        print("ECHO_NAME non impostato in .env: copia il nome esatto dalla tabella sopra.")
    elif echo is None:
        print(f"'{sa.env('ECHO_NAME')}' NON trovato tra i dispositivi.")
        print("Prova: 'Alexa, apri Spotify', oppure selezionalo una volta dall'app")
        print("Spotify, poi riesegui. Controlla anche che il nome in .env sia identico.")
    elif echo["is_restricted"]:
        print(f"'{echo['name']}' trovato ma BLOCCATO (is_restricted): non accetta comandi API.")
        print("Prova a toglierlo dai gruppi multi-speaker nell'app Alexa.")
    else:
        print(f"OK: '{echo['name']}' trovato e controllabile. ID: {echo['id']}")

    player = call("GET", "/me/player")
    print()
    if player.status_code == 204:
        print("Stato player: nessuna sessione attiva (si avviera' la playlist predefinita).")
    elif player.status_code == 200:
        p = player.json()
        item = (p.get("item") or {}).get("name", "?")
        dev = (p.get("device") or {}).get("name", "?")
        stato = "in riproduzione" if p.get("is_playing") else "in pausa"
        print(f"Stato player: '{item}' {stato} su '{dev}'.")
    else:
        print(f"Stato player non leggibile: {explain(player)}")

    if prova:
        if not echo or echo["is_restricted"]:
            sys.exit("\n--prova saltato: Echo non disponibile.")
        print("\nSposto la riproduzione sull'Echo...")
        r = call("PUT", "/me/player", json={"device_ids": [echo["id"]], "play": True})
        if r.status_code in (200, 202, 204):
            print("OK: comando accettato. Senti la musica sull'Echo?")
        else:
            print(f"Trasferimento fallito: {explain(r)}")


if __name__ == "__main__":
    main()
