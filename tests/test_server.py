import json
import time

import pytest

import server
import spotify_api as api
import spotify_auth as sa

ECHO = {"id": "E1", "name": "Cucina", "type": "Speaker", "is_restricted": False}
PHONE = {"id": "P1", "name": "iPhone", "type": "Smartphone", "is_restricted": False}


class Fake:
    """Spotify finto: dispositivi, stato del player e registro dei comandi."""

    def __init__(self):
        self.devices = [dict(ECHO), dict(PHONE)]
        self.state = None
        self.calls = []
        self.start_error = None

    def start(self, device_id, uri=None):
        self.calls.append(("start", device_id, uri))
        if self.start_error:
            raise self.start_error


@pytest.fixture
def fake(monkeypatch, tmp_path):
    f = Fake()
    monkeypatch.setattr(server, "STATE_FILE", tmp_path / "state.json")
    monkeypatch.setattr(server, "_last_result", None)
    monkeypatch.setattr(api, "devices", lambda: f.devices)
    monkeypatch.setattr(api, "playback_state", lambda: f.state)
    monkeypatch.setattr(api, "transfer", lambda d, play=True: f.calls.append(("transfer", d)))
    monkeypatch.setattr(api, "start", f.start)
    monkeypatch.setattr(sa, "auth_status", lambda: {"days_left": 100, "expires_on": "x", "warn": False})
    return f


def post(ip="192.168.1.20", token="test-token"):
    server._last_result = None
    headers = {"X-API-Token": token} if token else {}
    resp = server.app.test_client().post("/play", headers=headers, environ_base={"REMOTE_ADDR": ip})
    return resp.status_code, resp.get_json()


def playing_on(device_id, title="IMPULSIVE", is_playing=True):
    return {"item": {"name": title}, "device": {"id": device_id}, "is_playing": is_playing}


# ------------------------------------------------------------------ sicurezza

def test_rejects_outside_home_network(fake):
    assert post(ip="10.0.0.5")[0] == 403
    assert post(ip="100.64.0.1")[0] == 403  # Tailscale


@pytest.mark.parametrize("token", ["sbagliato", None])
def test_rejects_wrong_token(fake, token):
    status, body = post(token=token)
    assert status == 401 and body["message"] == "Token non valido"
    assert fake.calls == []


# ------------------------------------------------------------------- handoff

def test_phone_to_echo_keeps_same_playback(fake):
    fake.state = playing_on("P1")
    status, body = post()
    assert status == 200 and body["message"] == "IMPULSIVE ora su Cucina"
    assert fake.calls == [("transfer", "E1")]


def test_paused_on_phone_resumes_on_echo(fake):
    fake.state = playing_on("P1", is_playing=False)
    post()
    assert fake.calls == [("transfer", "E1")]


def test_echo_back_to_phone(fake):
    fake.state = playing_on("E1")
    status, body = post()
    assert body["message"] == "IMPULSIVE torna su iPhone"
    assert fake.calls == [("transfer", "P1")]


def test_phone_not_visible_asks_to_open_spotify(fake):
    fake.state = playing_on("E1")
    fake.devices = [dict(ECHO)]
    status, body = post()
    assert status == 200 and body["retry"] == "1"
    assert fake.calls == []


def test_nothing_playing_resumes_last_listening(fake):
    status, body = post()
    assert body["message"] == "Ripreso l'ultimo ascolto su Cucina"
    assert fake.calls == [("start", "E1", None)]


def test_nothing_playing_and_nothing_to_resume(fake):
    fake.start_error = api.SpotifyError("x", 404)
    status, body = post()
    assert status == 404 and "nessuna playlist" in body["message"]


def test_default_playlist_link_is_normalised(fake, monkeypatch):
    monkeypatch.setenv("DEFAULT_PLAYLIST_URI", "https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M?si=abc")
    post()
    assert fake.calls == [("start", "E1", "spotify:playlist:37i9dQZF1DXcBWIGoYBM5M")]


def test_echo_missing_uses_last_known_id(fake):
    fake.state = playing_on("P1")
    post()  # salva l'ID dell'Echo
    fake.devices = [dict(PHONE)]
    post()
    assert fake.calls[-1] == ("transfer", "E1")


def test_echo_missing_without_cache(fake):
    fake.devices = [dict(PHONE)]
    status, body = post()
    assert status == 404 and "Alexa, apri Spotify" in body["message"]


def test_restricted_echo(fake):
    fake.devices = [dict(ECHO, is_restricted=True)]
    assert post()[0] == 409


def test_double_tap_is_debounced(fake):
    fake.state = playing_on("P1")
    client = server.app.test_client()
    server._last_result = None
    kw = {"headers": {"X-API-Token": "test-token"}, "environ_base": {"REMOTE_ADDR": "127.0.0.1"}}
    first = client.post("/play", **kw).get_json()
    second = client.post("/play", **kw).get_json()
    assert first == second and len(fake.calls) == 1


# ------------------------------------------------------- scadenza autorizzazione

def test_expiry_warning_in_notification(fake, monkeypatch):
    monkeypatch.setattr(sa, "auth_status", lambda: {"days_left": 5, "expires_on": "x", "warn": True})
    fake.state = playing_on("P1")
    _, body = post()
    assert "scadenza tra 5 giorni" in body["message"]


def test_health_reports_days_left(fake):
    resp = server.app.test_client().get("/health", environ_base={"REMOTE_ADDR": "127.0.0.1"})
    body = resp.get_json()
    assert resp.status_code == 200 and body["ok"] is True and body["auth_days_left"] == 100


# ------------------------------------------------------------- errori Spotify

class R:
    def __init__(self, code, body, headers=None):
        self.status_code, self._body, self.headers = code, body, headers or {}
        self.text = json.dumps(body)

    def json(self):
        return self._body


@pytest.mark.parametrize(
    "code, body, headers, status, text",
    [
        (403, {"error": {"message": "Premium required", "reason": "PREMIUM_REQUIRED"}}, {}, 403, "Premium"),
        (429, {"error": {"message": "x"}, "reason": "QUOTA_EXCEEDED"}, {}, 429, "Quota"),
        (429, {"error": {"message": "rate"}}, {"Retry-After": "7"}, 429, "tra 7 s"),
        (404, {"error": {"message": "Device not found"}}, {}, 404, "Alexa"),
        (503, {}, {}, 502, "temporaneo"),
        (401, {"error": {"message": "expired"}}, {}, 401, "authorize.py"),
    ],
)
def test_spotify_errors_become_clear_messages(code, body, headers, status, text):
    with pytest.raises(api.SpotifyError) as exc:
        api.raise_for(R(code, body, headers), "test")
    assert exc.value.status == status and text in exc.value.message
