"""Gestione OAuth Spotify: configurazione, salvataggio e rinnovo dei token.

Usato sia dagli script di test sia dal server. I token stanno in tokens.json
(permessi 600), le credenziali dell'app in .env.
"""

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

import requests
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
TOKENS_FILE = BASE_DIR / "tokens.json"

load_dotenv(BASE_DIR / ".env")

AUTH_URL = "https://accounts.spotify.com/authorize"
TOKEN_URL = "https://accounts.spotify.com/api/token"
SCOPES = "user-read-playback-state user-modify-playback-state"

# Rinnova l'access token se scade entro questo margine (secondi)
REFRESH_MARGIN = 60

_lock = threading.Lock()


class ConfigError(RuntimeError):
    """Manca qualcosa in .env."""


class AuthError(RuntimeError):
    """Token assente o revocato: serve rifare l'autorizzazione."""


def env(name: str, required: bool = True) -> str:
    value = os.getenv(name, "").strip()
    if required and not value:
        raise ConfigError(f"Manca {name} nel file .env")
    return value


def client_credentials() -> tuple[str, str]:
    return env("SPOTIFY_CLIENT_ID"), env("SPOTIFY_CLIENT_SECRET")


# ---------------------------------------------------------------- tokens.json

def load_tokens() -> dict:
    if not TOKENS_FILE.exists():
        raise AuthError("Nessun token salvato: esegui prima authorize.py")
    try:
        return json.loads(TOKENS_FILE.read_text())
    except json.JSONDecodeError as exc:
        raise AuthError("tokens.json corrotto: esegui di nuovo authorize.py") from exc


def save_tokens(data: dict) -> None:
    """Scrittura atomica con permessi 600 (solo il proprietario legge)."""
    tmp = TOKENS_FILE.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as fh:
        json.dump(data, fh, indent=2)
    os.replace(tmp, TOKENS_FILE)


# ------------------------------------------------------------ token endpoint

def _token_request(payload: dict) -> dict:
    client_id, client_secret = client_credentials()
    try:
        resp = requests.post(
            TOKEN_URL,
            data=payload,
            auth=(client_id, client_secret),
            timeout=10,
        )
    except requests.RequestException as exc:
        raise AuthError(f"Spotify non raggiungibile per il token: {exc}") from exc

    if resp.status_code == 200:
        return resp.json()

    try:
        err = resp.json()
    except ValueError:
        err = {"error": resp.text[:200]}
    code = err.get("error", "unknown")
    desc = err.get("error_description", "")

    if code == "invalid_grant":
        raise AuthError(
            "Autorizzazione Spotify scaduta o revocata: esegui di nuovo authorize.py"
            + (f" ({desc})" if desc else "")
        )
    if code == "invalid_client":
        raise ConfigError(f"Client ID/Secret o Redirect URI errati: {desc}")
    raise AuthError(f"Errore token Spotify ({resp.status_code}): {code} {desc}".strip())


def _store(result: dict, previous: dict | None = None) -> dict:
    now = int(time.time())
    data = {
        # Spotify fa scadere il refresh token N giorni dopo il consenso iniziale;
        # i rinnovi dell'access token NON spostano questa data.
        "authorized_at": (previous or {}).get("authorized_at", now),
        "access_token": result["access_token"],
        # Spotify non sempre restituisce un nuovo refresh token: tieni il vecchio
        "refresh_token": result.get("refresh_token")
        or (previous or {}).get("refresh_token"),
        "expires_at": now + int(result.get("expires_in", 3600)),
        "scope": result.get("scope", (previous or {}).get("scope", "")),
    }
    if not data["refresh_token"]:
        raise AuthError("Spotify non ha restituito un refresh token")
    save_tokens(data)
    return data


def exchange_code(code: str) -> dict:
    """Scambia il codice di autorizzazione con access + refresh token."""
    result = _token_request(
        {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": env("SPOTIFY_REDIRECT_URI"),
        }
    )
    return _store(result)


def refresh(tokens: dict | None = None) -> dict:
    tokens = tokens or load_tokens()
    result = _token_request(
        {"grant_type": "refresh_token", "refresh_token": tokens["refresh_token"]}
    )
    return _store(result, previous=tokens)


def auth_lifetime_days() -> int:
    """Durata dell'autorizzazione (dashboard Spotify -> Refresh Token Lifetime)."""
    return int(env("AUTH_LIFETIME_DAYS", required=False) or 180)


def warn_days() -> int:
    return int(env("AUTH_WARN_DAYS", required=False) or 14)


def auth_status(tokens: dict | None = None) -> dict:
    """Giorni rimasti prima di dover rifare authorize.py."""
    tokens = tokens or load_tokens()
    authorized_at = int(tokens.get("authorized_at") or 0)
    if not authorized_at:
        return {"days_left": None, "expires_on": None, "warn": False}
    expires = authorized_at + auth_lifetime_days() * 86400
    days_left = int((expires - time.time()) // 86400)
    return {
        "days_left": days_left,
        "expires_on": time.strftime("%d/%m/%Y", time.localtime(expires)),
        "warn": days_left <= warn_days(),
    }


def get_access_token(force_refresh: bool = False) -> str:
    """Restituisce un access token valido, rinnovandolo se serve."""
    with _lock:
        tokens = load_tokens()
        expiring = tokens.get("expires_at", 0) - time.time() < REFRESH_MARGIN
        if force_refresh or expiring:
            tokens = refresh(tokens)
        return tokens["access_token"]
