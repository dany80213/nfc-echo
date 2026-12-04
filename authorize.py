"""Autorizzazione Spotify da eseguire UNA volta sul Raspberry (anche senza schermo).

1. Lo script stampa un link.
2. Lo apri nel browser del Mac o dell'iPhone e accedi a Spotify.
3. Il browser finisce su http://127.0.0.1:8888/callback?code=... e mostra
   un errore di connessione: e' normale.
4. Copi l'URL intero dalla barra degli indirizzi e lo incolli qui.
"""

from __future__ import annotations

import secrets
import sys
from urllib.parse import parse_qs, urlencode, urlparse

import spotify_auth as sa


def build_auth_url(state: str) -> str:
    client_id, _ = sa.client_credentials()
    params = {
        "client_id": client_id,
        "response_type": "code",
        "redirect_uri": sa.env("SPOTIFY_REDIRECT_URI"),
        "scope": sa.SCOPES,
        "state": state,
        # Mostra sempre la schermata di consenso (utile se cambi account)
        "show_dialog": "true",
    }
    return f"{sa.AUTH_URL}?{urlencode(params)}"


def parse_redirect(pasted: str, expected_state: str) -> str:
    query = parse_qs(urlparse(pasted.strip()).query)
    if "error" in query:
        raise SystemExit(f"Spotify ha rifiutato l'accesso: {query['error'][0]}")
    if query.get("state", [""])[0] != expected_state:
        raise SystemExit("Il parametro 'state' non corrisponde: ricomincia da capo.")
    code = query.get("code", [""])[0]
    if not code:
        raise SystemExit("Nell'URL incollato non c'e' il parametro 'code'.")
    return code


def main() -> None:
    try:
        state = secrets.token_urlsafe(16)
        url = build_auth_url(state)
    except sa.ConfigError as exc:
        sys.exit(f"Errore di configurazione: {exc}")

    print("\n1) Apri questo link in un browser e accedi a Spotify:\n")
    print(url)
    print(
        "\n2) Dopo il consenso il browser mostrera' un errore su 127.0.0.1: e' normale."
        "\n3) Copia l'URL completo dalla barra degli indirizzi e incollalo qui sotto.\n"
    )
    pasted = input("URL: ")
    code = parse_redirect(pasted, state)

    try:
        tokens = sa.exchange_code(code)
    except (sa.AuthError, sa.ConfigError) as exc:
        sys.exit(f"Scambio del codice fallito: {exc}")

    print(f"\nFatto. Token salvati in {sa.TOKENS_FILE} (permessi 600).")
    print(f"Scope concessi: {tokens.get('scope')}")
    print("Prossimo passo: python list_devices.py")


if __name__ == "__main__":
    main()
