"""Client minimo per la Web API Spotify, con errori tradotti in messaggi chiari."""

from __future__ import annotations

import time

import requests

import spotify_auth as sa

API = "https://api.spotify.com/v1"


class SpotifyError(RuntimeError):
    """Errore da mostrare all'utente. `status` e' il codice HTTP da restituire."""

    def __init__(self, message: str, status: int = 502, retry_after: int | None = None):
        super().__init__(message)
        self.message = message
        self.status = status
        self.retry_after = retry_after


def _error_details(resp: requests.Response) -> tuple[str, str]:
    try:
        body = resp.json()
    except ValueError:
        return "", resp.text[:200]
    err = body.get("error", body) if isinstance(body, dict) else {}
    if not isinstance(err, dict):
        return body.get("reason", ""), str(err)
    reason = err.get("reason") or body.get("reason", "")
    return reason, err.get("message", "")


def raise_for(resp: requests.Response, context: str) -> None:
    """Converte una risposta di errore Spotify in SpotifyError con un messaggio leggibile."""
    code = resp.status_code
    if code < 400:
        return
    reason, msg = _error_details(resp)

    if code == 401:
        raise SpotifyError(
            "Autorizzazione Spotify non valida: rifai authorize.py sul Raspberry", 401
        )
    if code == 403:
        if reason == "PREMIUM_REQUIRED" or "premium" in msg.lower():
            raise SpotifyError("Serve Spotify Premium per controllare la riproduzione", 403)
        if "scope" in msg.lower():
            raise SpotifyError("Permessi Spotify insufficienti: rifai authorize.py", 403)
        if "restrict" in msg.lower():
            raise SpotifyError("L'Echo non accetta comandi in questo momento", 403)
        raise SpotifyError(
            f"Spotify ha rifiutato il comando ({context}). Account in User Management?", 403
        )
    if code == 404:
        raise SpotifyError("Echo non raggiungibile: di' 'Alexa, apri Spotify' e riprova", 404)
    if code == 429:
        retry = int(resp.headers.get("Retry-After", "0") or 0) or None
        if reason == "QUOTA_EXCEEDED":
            raise SpotifyError("Quota Spotify esaurita per oggi, riprova piu' tardi", 429, retry)
        wait = f" tra {retry} s" if retry else " tra poco"
        raise SpotifyError(f"Troppe richieste a Spotify, riprova{wait}", 429, retry)
    if code >= 500:
        raise SpotifyError("Spotify ha un problema temporaneo, riprova tra poco", 502)
    raise SpotifyError(f"Errore Spotify {code} ({context}): {msg}".strip(), 502)


def call(method: str, path: str, *, context: str = "", **kwargs) -> requests.Response:
    """Chiama l'API; rinnova il token una volta su 401 e ritenta una volta su 5xx/rete."""
    last_exc: Exception | None = None
    force = False
    for attempt in range(3):
        try:
            token = sa.get_access_token(force_refresh=force)
        except sa.AuthError as exc:
            raise SpotifyError(f"{exc}", 401) from exc
        except sa.ConfigError as exc:
            raise SpotifyError(f"Configurazione: {exc}", 500) from exc
        try:
            resp = requests.request(
                method,
                f"{API}{path}",
                headers={"Authorization": f"Bearer {token}"},
                timeout=10,
                **kwargs,
            )
        except requests.RequestException as exc:
            last_exc = exc
            time.sleep(1)
            continue
        if resp.status_code == 401 and not force:
            force = True
            continue
        if resp.status_code >= 500 and attempt == 0:
            time.sleep(1)
            continue
        raise_for(resp, context or f"{method} {path}")
        return resp
    if last_exc is not None:
        raise SpotifyError("Spotify non raggiungibile: il Raspberry e' online?", 504) from last_exc
    raise_for(resp, context or f"{method} {path}")
    return resp


# ----------------------------------------------------------------- operazioni

def devices() -> list[dict]:
    return call("GET", "/me/player/devices", context="elenco dispositivi").json().get(
        "devices", []
    )


def playback_state() -> dict | None:
    """Stato del player, oppure None se non c'e' nessuna sessione attiva."""
    resp = call("GET", "/me/player", context="stato player")
    if resp.status_code == 204 or not resp.content:
        return None
    return resp.json()


def transfer(device_id: str, play: bool = True) -> None:
    call(
        "PUT",
        "/me/player",
        json={"device_ids": [device_id], "play": play},
        context="trasferimento",
    )


def start(device_id: str, context_uri: str | None = None) -> None:
    body = {"context_uri": context_uri} if context_uri else None
    call(
        "PUT",
        "/me/player/play",
        params={"device_id": device_id},
        json=body,
        context="avvio riproduzione",
    )
