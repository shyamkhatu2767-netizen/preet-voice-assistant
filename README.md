# Preet — AI Voice Call Assistant & Morning Briefing

**Preet** (sweet female Hindi AI assistant, installable PWA + FastAPI backend + Android Capacitor APK wrapper) jo:
1. **Calls uthati hai & details leti hai** — **Twilio** (TwiML voice + speech-to-text) aur **Exotel** (India telephony Passthru/Voicebot webhook) ke through.
2. **Stocks analyse karti hai** — Indian NSE/BSE default watchlist (`^NSEI`, `^BSESN`, `RELIANCE.NS`, `TCS.NS`, `HDFCBANK.NS`, `INFY.NS`) ya koi bhi global symbol (`yfinance` live data + SMA20/50, RSI14, 52W high distance, volume ratio).
3. **Roz subah bol kar pyari briefing deti hai** — Hinglish spoken script + MP3 audio (**`edge-tts`** default **`hi-IN-SwaraNeural`**, tone `-4%` / `+2Hz`; warm alt **`en-IN-NeerjaExpressiveNeural`**; male alt **`hi-IN-MadhurNeural`** / **`en-IN-PrabhatNeural`**; **`gTTS`** fallback), briefing history, browser voice playback, aur optional **Twilio outbound phone call** (`Polly.Aditi`).

---

## 1. Local Install & Run (1 Command)

```bash
chmod +x start.sh
./start.sh
```

Installed CLI commands:
- `.venv/bin/preet-server` — FastAPI server + installable PWA UI
- `.venv/bin/preet-briefing` — morning briefing generator (`--call` ke saath Twilio outbound call)

---

## 2. Cloud Deploy (Render / Railway)

### Render (Blueprint)
Repo mein [render.yaml](render.yaml) ready hai:
1. Render dashboard mein **New → Blueprint** select karke yeh GitHub repo connect karein.
2. Persistent disk (`/app/data`, 1 GB) aur `/health` check automatic configure ho jayenge.
3. Environment variables mein apna `PUBLIC_BASE_URL` aur Twilio/Exotel keys bharein.

### Railway
Repo mein [railway.json](railway.json) ready hai:
1. Railway mein **New Project → Deploy from GitHub repo** select karein.
2. Railway automatically `Dockerfile` build karega aur `$PORT` + `/health` check use karega.
3. Persistent volume `/app/data` attach karein aur Twilio/Exotel env vars add karein.

### Docker (Any VPS)
```bash
cp .env.example .env
docker compose up -d --build
```

---

## 3. Android APK (Capacitor Wrapper)

`mobile/` folder mein ready-to-build Capacitor Android project hai:

```bash
cd mobile
./build-apk.sh
```

Output APK: `mobile/android/app/build/outputs/apk/debug/app-debug.apk`

Phone mein install karke apna deployed **Render / Railway HTTPS URL** daalein aur **Connect & Open Preet** tap karein. (Agar hardcoded URL bundle karna ho toh `mobile/capacitor.config.json` mein `"server": { "url": "https://your-app.onrender.com" }` add karke rebuild karein.)

---

## 4. Webhook Setup (Live Phone Calls)

- **Twilio Incoming (POST):** `https://<your-domain>/webhooks/twilio/voice`
- **Twilio Status Callback (POST):** `https://<your-domain>/webhooks/twilio/status`
- **Exotel Passthru / Voicebot (GET/POST):** `https://<your-domain>/webhooks/exotel/call`

---

## 5. Daily Morning Briefing (8:30 AM IST)

```bash
.venv/bin/preet-briefing          # Script + MP3 audio
.venv/bin/preet-briefing --call   # Script + MP3 + Twilio phone call
```

Linux `crontab -e` (8:30 AM IST = 03:00 UTC):
```cron
0 3 * * * cd /path/to/voice-assistant && .venv/bin/preet-briefing --call >> data/briefing.log 2>&1
```

---

## 6. Run Tests
```bash
.venv/bin/pytest -v
```

> **Security:** API keys/tokens kabhi chat ya git mein commit na karein — sirf `.env` ya cloud env vars mein rakhein. Stock analysis sirf research/informational jankari ke liye hai, financial advice nahi.
