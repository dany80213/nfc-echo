"""Server NFC -> Spotify -> Echo.

POST /play   header  X-API-Token: <API_TOKEN>
             risposta JSON {"ok": bool, "message": "..."} da mostrare come notifica
GET  /health nessun dato sensibile, utile per i test
"""

from __future__ import annotations

import hmac
import ipaddress
import json
import logging
import os
import re
import threading
import time

from flask import Flask, jsonify, request

import spotify_api as api
import spotify_auth as sa

log = logging.getLogger("nfc-echo")
logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

STATE_FILE = sa.BASE_DIR / "state.json"
DEBOUNCE_SECONDS = 4  # l'NFC a volte scatta due volte di fila

app = Flask(__name__)
_play_lock = threading.Lock()
_last_result: tuple[float, dict, int] | None = None


# --------------------------------------------------------------- configurazione

def allowed_networks() -> list[ipaddress._BaseNetwork]:
    raw = sa.env("ALLOWED_NETWORKS", required=False) or "192.168.0.0/16,127.0.0.1/32"
    return [ipaddress.ip_network(n.strip(), strict=False) for n in raw.split(",") if n.strip()]


def playlist_uri() -> str | None:
    """Accetta sia spotify:playlist:ID sia il link https://open.spotify.com/playlist/ID."""
    raw = sa.env("DEFAULT_PLAYLIST_URI", required=False)
    if not raw:
        return None
    m = re.search(r"playlist[/:]([A-Za-z0-9]{22})", raw)
    return f"spotify:playlist:{m.group(1)}" if m else raw


def load_state() -> dict:
    try:
        return json.loads(STATE_FILE.read_text())
    except (OSError, ValueError):
        return {}


def save_state(data: dict) -> None:
    try:
        STATE_FILE.write_text(json.dumps(data))
    except OSError as exc:
        log.warning("Impossibile salvare state.json: %s", exc)


# ------------------------------------------------------------------- sicurezza

@app.before_request
def only_home_network():
    try:
        ip = ipaddress.ip_address(request.remote_addr or "")
    except ValueError:
        return _reply(False, "Indirizzo di origine non valido", 403)
    if ip.version == 6 and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    if not any(ip in net for net in allowed_networks()):
        log.warning("Richiesta rifiutata da %s", ip)
        return _reply(False, "Accesso consentito solo dalla rete di casa", 403)
    return None


def token_ok() -> bool:
    expected = sa.env("API_TOKEN", required=False)
    if not expected:
        return False
    given = request.headers.get("X-API-Token", "")
    if not given and request.headers.get("Authorization", "").startswith("Bearer "):
        given = request.headers["Authorization"][7:]
    return hmac.compare_digest(given.encode(), expected.encode())


def _reply(ok: bool, message: str, status: int = 200, **extra):
    return jsonify({"ok": ok, "message": message, **extra}), status


# ------------------------------------------------------------------ logica play

class NeedPhoneApp(Exception):
    """L'iPhone non e' visibile in Spotify: il comando rapido apre Spotify e riprova."""


def find_phone(devices: list[dict]) -> dict | None:
    """Il telefono: per nome se PHONE_NAME e' impostato, altrimenti il primo smartphone."""
    wanted = sa.env("PHONE_NAME", required=False).casefold()
    for dev in devices:
        if dev.get("is_restricted") or not dev.get("id"):
            continue
        if wanted and dev.get("name", "").casefold() == wanted:
            return dev
        if not wanted and dev.get("type", "").casefold() == "smartphone":
            return dev
    return None


def find_echo(devices: list[dict]) -> tuple[str, str]:
    """Restituisce (id, nome) dell'Echo; usa l'ultimo ID noto se non e' in elenco."""
    name = sa.env("ECHO_NAME")
    wanted = name.casefold()
    for dev in devices:
        if dev.get("name", "").casefold() == wanted:
            if dev.get("is_restricted"):
                raise api.SpotifyError(f"{dev['name']} non accetta comandi da Spotify", 409)
            if dev.get("id"):
                save_state({**load_state(), "echo_id": dev["id"]})
                return dev["id"], dev["name"]
    cached = load_state().get("echo_id")
    if cached:
        log.info("%s non in elenco: provo con l'ultimo ID noto", name)
        return cached, name
    raise api.SpotifyError(
        f"{name} non trovato: di' 'Alexa, apri Spotify' e riavvicina il telefono", 404
    )


def handoff() -> str:
    devices = api.devices()
    echo_id, echo_name = find_echo(devices)
    state = api.playback_state()

    if state and state.get("item"):
        item = state["item"]
        title = item.get("name", "brano")
        current = (state.get("device") or {}).get("id")
        if current == echo_id and state.get("is_playing"):
            # Come l'Handoff dell'HomePod: se suona gia' sull'Echo, torna sul telefono
            phone = find_phone(devices)
            if phone is None:
                raise NeedPhoneApp(
                    f"{title} e' gia' su {echo_name}. Apri Spotify sul telefono per riprenderla li'"
                )
            api.transfer(phone["id"], play=True)
            return f"{title} torna su {phone['name']}"
        api.transfer(echo_id, play=True)
        return f"{title} ora su {echo_name}"

    # Nessuna sessione attiva: playlist predefinita, altrimenti riprende l'ultimo ascolto
    uri = playlist_uri()
    if uri:
        api.start(echo_id, uri)
        return f"Avviata la playlist predefinita su {echo_name}"
    try:
        api.start(echo_id)
    except api.SpotifyError as exc:
        if exc.status == 404:
            raise api.SpotifyError(
                "Niente in riproduzione e nessuna playlist predefinita impostata", 404
            ) from exc
        raise
    return f"Ripreso l'ultimo ascolto su {echo_name}"


def expiry_note() -> str:
    """Promemoria aggiunto alla notifica quando l'autorizzazione sta per scadere."""
    try:
        status = sa.auth_status()
    except sa.AuthError:
        return ""
    if not status["warn"]:
        return ""
    days = status["days_left"]
    when = "oggi" if days <= 0 else f"tra {days} giorni"
    return f"\nAutorizzazione Spotify in scadenza {when}: rifai authorize.py"


@app.post("/play")
def play():
    global _last_result
    if not token_ok():
        log.warning("Token errato da %s", request.remote_addr)
        return _reply(False, "Token non valido", 401)

    with _play_lock:
        now = time.monotonic()
        if _last_result and now - _last_result[0] < DEBOUNCE_SECONDS:
            _, body, status = _last_result
            return jsonify(body), status
        try:
            message = handoff() + expiry_note()
            body, status = {"ok": True, "message": message}, 200
            log.info("OK: %s", message)
        except NeedPhoneApp as exc:
            # Non va in cache: il comando rapido riprova subito dopo aver aperto Spotify
            log.info("Telefono non visibile, chiedo di aprire Spotify")
            return jsonify({"ok": True, "message": str(exc), "retry": "1"}), 200
        except api.SpotifyError as exc:
            body, status = {"ok": False, "message": exc.message}, exc.status
            if exc.retry_after:
                body["retry_after"] = exc.retry_after
            log.warning("Errore: %s", exc.message)
        except sa.ConfigError as exc:
            body, status = {"ok": False, "message": f"Configurazione: {exc}"}, 500
            log.error("Config: %s", exc)
        except Exception:  # non far cadere il server per un errore imprevisto
            log.exception("Errore imprevisto")
            body, status = {"ok": False, "message": "Errore interno, vedi i log del Raspberry"}, 500
        _last_result = (time.monotonic(), body, status)
        return jsonify(body), status


@app.get("/health")
def health():
    try:
        status = sa.auth_status()
    except sa.AuthError as exc:
        return _reply(False, str(exc))
    return _reply(True, "ok", auth_days_left=status["days_left"], auth_expires_on=status["expires_on"])


def main() -> None:
    from waitress import serve

    host = os.getenv("HOST", "0.0.0.0")
    port = int(os.getenv("PORT", "8765"))
    if not sa.env("API_TOKEN", required=False):
        raise SystemExit("API_TOKEN mancante in .env")
    log.info("In ascolto su %s:%s", host, port)
    serve(app, host=host, port=port, threads=4)


if __name__ == "__main__":
    main()
