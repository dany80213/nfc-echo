import check_auth
import spotify_auth as sa


def setup(monkeypatch, status=None, error=None, telegram=True):
    sent = []

    def refresh():
        if error:
            raise error

    monkeypatch.setattr(sa, "refresh", refresh)
    monkeypatch.setattr(sa, "auth_status", lambda: status)
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "bot" if telegram else "")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "42" if telegram else "")

    class Resp:
        status_code = 200

    monkeypatch.setattr(check_auth.requests, "post", lambda url, json, timeout: sent.append(json) or Resp())
    return sent


def test_ok_sends_nothing(monkeypatch):
    sent = setup(monkeypatch, {"days_left": 90, "expires_on": "x", "warn": False})
    assert check_auth.main() == 0 and sent == []


def test_near_expiry_sends_telegram(monkeypatch):
    sent = setup(monkeypatch, {"days_left": 6, "expires_on": "10/06/2027", "warn": True})
    assert check_auth.main() == 1
    assert sent[0]["chat_id"] == "42" and "tra 6 giorni" in sent[0]["text"]


def test_revoked_sends_telegram(monkeypatch):
    sent = setup(monkeypatch, error=sa.AuthError("revocata"))
    assert check_auth.main() == 2 and "non valida" in sent[0]["text"]


def test_without_telegram_only_logs(monkeypatch, capsys):
    sent = setup(monkeypatch, {"days_left": 3, "expires_on": "x", "warn": True}, telegram=False)
    assert check_auth.main() == 1 and sent == []
    assert "scade tra 3 giorni" in capsys.readouterr().out
