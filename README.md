# NFC Echo — Spotify dal telefono all'Echo con una card NFC

Avvicini l'iPhone a una card NFC accanto all'Amazon Echo e la musica di Spotify
**continua sull'Echo dallo stesso punto**, come l'Handoff dell'HomePod.
Riavvicini il telefono e la musica **torna sull'iPhone** (o sulle AirPods, se
sono collegate).

```
iPhone ──tocco NFC──▶ Comandi Rapidi ──POST /play──▶ Raspberry Pi (questo server)
                                                         │
                                                         ▼
                                Echo ◀── Spotify Connect ── Spotify Web API
```

## Come si comporta

| Situazione quando tocchi la card | Cosa succede |
|---|---|
| Spotify suona (o è in pausa) sul telefono | La stessa riproduzione passa all'Echo: brano, punto e coda |
| Spotify suona già sull'Echo | Torna sul telefono (iOS sceglie l'uscita: altoparlante o AirPods) |
| Sull'Echo, ma l'iPhone non è visibile a Spotify | Il comando rapido apre Spotify, aspetta 2 s e riprova |
| Nessuna sessione Spotify aperta | Parte la playlist predefinita, oppure riprende l'ultimo ascolto |
| Qualcosa va storto | Notifica con il motivo: Echo non trovato, Premium mancante, troppe richieste… |

Un doppio tocco entro 4 secondi viene ignorato. Il server accetta richieste
solo dalla rete di casa e solo con il token segreto.

## Requisiti

- **Spotify Premium.** Da febbraio 2026 le app in *Development Mode* richiedono
  Premium per il proprietario, e i comandi di riproduzione funzionano solo con
  Premium.
- Un'app su [developer.spotify.com/dashboard](https://developer.spotify.com/dashboard), in Development Mode
  (massimo 5 utenti).
- Un Raspberry Pi (o qualunque Linux con systemd) e Python 3.11 o superiore.
- Un Echo collegato a Spotify nell'app Alexa e visibile in Spotify Connect.
- iPhone con Comandi Rapidi e una card o tag NFC.

## 1. Configurare l'app Spotify

1. Nella dashboard: **Create app**, spunta **Web API**.
2. **Redirect URI:** `http://127.0.0.1:8888/callback`. Spotify non accetta
   `localhost`: usa l'IP di loopback. Dopo aver salvato, controlla che non sia
   diventato `localhost`.
3. **User Management:** aggiungi l'account Spotify che userai.
4. Copia **Client ID** e **Client Secret**.
5. Nota il **Refresh Token Lifetime** (oggi 180 giorni): dopo questo periodo
   l'autorizzazione va rifatta (vedi [Rinnovo](#rinnovo-dellautorizzazione)).

## 2. Installare sul Raspberry

Dal Mac, copia il progetto e installalo:

```bash
./deploy.sh utente@raspberrypi.local
```

La prima volta `install.sh` crea `.env` con un token segreto generato e si
ferma. Sul Pi apri il file e compila i valori:

```bash
nano ~/nfc-echo/.env
```

| Variabile | Cosa mettere |
|---|---|
| `SPOTIFY_CLIENT_ID`, `SPOTIFY_CLIENT_SECRET` | Dalla dashboard |
| `ECHO_NAME` | Nome esatto dell'Echo in Spotify Connect (lo trovi con `list_devices.py`) |
| `PHONE_NAME` | Opzionale. Vuoto = il primo smartphone che Spotify vede |
| `DEFAULT_PLAYLIST_URI` | Opzionale. Link o URI di una **tua** playlist |
| `ALLOWED_NETWORKS` | Reti da cui accettare richieste, es. `192.168.1.0/24` |
| `AUTH_LIFETIME_DAYS`, `AUTH_WARN_DAYS` | Durata dell'autorizzazione e preavviso (180 / 14) |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | Opzionali, per l'avviso di scadenza su Telegram |

Poi autorizza Spotify (una volta sola) e riavvia l'installazione:

```bash
cd ~/nfc-echo && .venv/bin/python authorize.py
```

```bash
./install.sh
```

`authorize.py` stampa un link: aprilo da un browser qualunque e accetta. Il
browser finisce su `http://127.0.0.1:8888/callback?...` con un errore di
connessione: è normale. Copia quell'URL e incollalo nel terminale. Funziona
anche con un Pi senza schermo.

`install.sh` installa due unità systemd:

- `nfc-echo.service`: il server sulla porta 8765, riavviato da solo se cade;
- `nfc-echo-check.timer`: ogni giorno alle 10 controlla l'autorizzazione.

## 3. Comandi Rapidi sull'iPhone

**Il comando rapido.** Generalo sul Mac (serve `shortcuts`, incluso in macOS):

```bash
python3 tools/build_shortcut.py --url http://IP-DEL-PI:8765/play --token IL-TUO-API_TOKEN
```

```bash
open "Musica su Echo.shortcut"
```

Tocca **Aggiungi comando rapido**: con iCloud arriva anche sull'iPhone. Il file
contiene il token, quindi non condividerlo e non metterlo nel repository
(`.gitignore` lo esclude già).

<details>
<summary>Oppure crealo a mano sull'iPhone</summary>

1. **Ottieni contenuto di URL**: `http://IP-DEL-PI:8765/play`, metodo **POST**,
   intestazione `X-API-Token` = il tuo `API_TOKEN`.
2. **Ottieni valore dizionario** `message` da *Contenuti dell'URL*.
3. **Mostra notifica** con *Valore dizionario*.

Se vuoi anche il caso "iPhone non visibile", aggiungi prima del punto 2: *Ottieni
valore* `retry` → **Se** *ha un valore* → **Apri app** Spotify → **Attendi** 2 s
→ ripeti la richiesta.
</details>

**L'automazione NFC.**

1. Comandi Rapidi → **Automazione** → **+** → **NFC** → **Scansiona**, poi
   avvicina la card.
2. Azione: **Esegui comando rapido → Musica su Echo**.
3. Scegli **Esegui immediatamente** e disattiva **Notifica quando eseguita**.
4. Al primo tocco iOS chiede l'accesso alla rete locale: **Consenti**.

## Testare ogni pezzo

Sul Mac, senza toccare Spotify:

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
```

```bash
.venv/bin/python -m pytest -q
```

I test coprono OAuth, rinnovo e revoca del token, filtro di rete, token errato,
tutti i casi di handoff, doppio tocco, scadenza e la traduzione degli errori
Spotify (401, 403 Premium, 404, 429 con `QUOTA_EXCEEDED` o `Retry-After`, 5xx).

Sul Raspberry, con Spotify vero:

| Cosa | Comando |
|---|---|
| Dispositivi visti da Spotify e stato del player | `.venv/bin/python list_devices.py` |
| Spostare davvero la musica sull'Echo | `.venv/bin/python list_devices.py --prova` |
| Il server è vivo, giorni di autorizzazione rimasti | `curl http://127.0.0.1:8765/health` |
| Un tocco simulato | `curl -X POST http://127.0.0.1:8765/play -H "X-API-Token: $(grep ^API_TOKEN= .env \| cut -d= -f2-)"` |
| Controllo scadenza manuale | `.venv/bin/python check_auth.py` |
| Log del server | `journalctl -u nfc-echo -f` |
| Prossimo controllo programmato | `systemctl list-timers nfc-echo-check.timer` |

Dal Mac puoi provare il comando rapido senza iPhone:
`shortcuts run "Musica su Echo"`.

## Rinnovo dell'autorizzazione

Spotify fa scadere il refresh token **180 giorni dopo il consenso iniziale**, e
i rinnovi automatici non spostano questa data. Il progetto ti avvisa in due modi:

- **nella notifica della card**, a partire da 14 giorni prima;
- **su Telegram**, ogni giorno nello stesso periodo, se hai configurato
  `TELEGRAM_BOT_TOKEN` e `TELEGRAM_CHAT_ID`. Senza Telegram l'avviso finisce
  solo nel log.

Per rinnovare, sul Pi:

```bash
cd ~/nfc-echo && .venv/bin/python authorize.py
```

Il server non va riavviato.

## Problemi comuni

| Messaggio | Cosa fare |
|---|---|
| *Cucina non trovato* | Di' "Alexa, apri Spotify" o scegli l'Echo una volta dall'app Spotify. Alcuni Echo compaiono solo se svegli. |
| *non accetta comandi da Spotify* | Echo "restricted": toglilo dai gruppi multi-speaker nell'app Alexa. |
| *Serve Spotify Premium* | L'account autorizzato non è Premium. |
| *Spotify ha rifiutato il comando* | Account non presente in **User Management** nella dashboard. |
| *Autorizzazione … rifai authorize.py* | Token scaduto o revocato: vedi sopra. |
| *Quota Spotify esaurita* | Il limite è per account sviluppatore ed è condiviso da tutte le tue app. |
| Errore di connessione nel comando rapido | Non sei sulla rete di casa, oppure il Pi è spento. |

## Struttura

```
server.py           API HTTP (Flask + waitress): /play, /health
spotify_api.py      chiamate Spotify e traduzione degli errori in messaggi
spotify_auth.py     OAuth, tokens.json (permessi 600), rinnovo, scadenza
authorize.py        autorizzazione una tantum, anche senza schermo
list_devices.py     diagnosi: dispositivi, stato, prova di trasferimento
check_auth.py       controllo giornaliero della scadenza (+ Telegram)
systemd/            unità del server e del timer (modelli per install.sh)
install.sh          installazione e aggiornamento sul Pi
deploy.sh           copia dal Mac al Pi ed esegue install.sh
tools/build_shortcut.py   genera e firma il comando rapido
tests/              test automatici (pytest)
```

## Licenza e crediti

Rilasciato con licenza [MIT](LICENSE) © 2026 Daniele Porcaro.

Puoi usarlo, modificarlo e ridistribuirlo liberamente, anche per scopi
commerciali, **a condizione di mantenere l'avviso di copyright e il testo della
licenza** in ogni copia o parte sostanziale. Se lo usi in un tuo progetto,
cita l'autore, ad esempio con *"Basato su NFC Echo di Daniele Porcaro"*.

Spotify è un marchio di Spotify AB, Amazon Echo e Alexa sono marchi di Amazon.
Questo progetto non è affiliato a nessuna delle due aziende.
