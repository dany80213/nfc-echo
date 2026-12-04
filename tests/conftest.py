import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# Valori finti: i test non chiamano mai Spotify
os.environ.update(
    SPOTIFY_CLIENT_ID="cid",
    SPOTIFY_CLIENT_SECRET="secret",
    SPOTIFY_REDIRECT_URI="http://127.0.0.1:8888/callback",
    API_TOKEN="test-token",
    ECHO_NAME="Cucina",
    ALLOWED_NETWORKS="192.168.1.0/24,127.0.0.1/32",
    DEFAULT_PLAYLIST_URI="",
    PHONE_NAME="",
    AUTH_LIFETIME_DAYS="180",
    AUTH_WARN_DAYS="14",
)
