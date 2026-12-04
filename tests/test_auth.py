import json
import time

import pytest

import authorize
import spotify_auth as sa


class FakeResp:
    def __init__(self, code, body):
        self.status_code = code
        self._body = body
        self.text = json.dumps(body)

    def json(self):
        return self._body


@pytest.fixture
def tokens_file(tmp_path, monkeypatch):
    path = tmp_path / "tokens.json"
    monkeypatch.setattr(sa, "TOKENS_FILE", path)
    return path


@pytest.fixture
def fake_spotify(monkeypatch):
    def post(url, data, auth, timeout):
        if data["grant_type"] == "authorization_code":
            return FakeResp(200, {"access_token": "A1", "refresh_token": "R1", "expires_in": 3600, "scope": "s"})
        if data["refresh_token"] == "R1":
            return FakeResp(200, {"access_token": "A2", "expires_in": 3600})
        return FakeResp(400, {"error": "invalid_grant", "error_description": "Refresh token revoked"})

    monkeypatch.setattr(sa.requests, "post", post)


def test_auth_url_uses_loopback_redirect():
    url = authorize.build_auth_url("st")
    assert "redirect_uri=http%3A%2F%2F127.0.0.1%3A8888%2Fcallback" in url
    assert "user-modify-playback-state" in url


def test_parse_redirect_checks_state():
    ok = "http://127.0.0.1:8888/callback?code=ABC&state=st"
    assert authorize.parse_redirect(ok, "st") == "ABC"
    with pytest.raises(SystemExit):
        authorize.parse_redirect("http://127.0.0.1:8888/callback?code=ABC&state=x", "st")


def test_exchange_saves_private_file_and_refreshes(tokens_file, fake_spotify):
    sa.exchange_code("ABC")
    assert oct(tokens_file.stat().st_mode & 0o777) == "0o600"
    assert sa.get_access_token() == "A1"

    data = json.loads(tokens_file.read_text())
    authorized_at = data["authorized_at"]
    data["expires_at"] = 0
    sa.save_tokens(data)
    assert sa.get_access_token() == "A2"

    after = json.loads(tokens_file.read_text())
    assert after["refresh_token"] == "R1"  # tenuto anche se Spotify non lo rimanda
    assert after["authorized_at"] == authorized_at  # il rinnovo non sposta la scadenza


def test_revoked_token_asks_for_reauth(tokens_file, fake_spotify):
    sa.save_tokens({"access_token": "x", "refresh_token": "BAD", "expires_at": 0})
    with pytest.raises(sa.AuthError, match="authorize.py"):
        sa.get_access_token()


@pytest.mark.parametrize("age_days, warn", [(0, False), (160, False), (170, True), (181, True)])
def test_auth_status_warns_near_expiry(age_days, warn):
    status = sa.auth_status({"authorized_at": time.time() - age_days * 86400})
    assert status["warn"] is warn
    assert status["days_left"] in (180 - age_days - 1, 180 - age_days)
