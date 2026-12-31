"""FastAPI server for Twilio/Exotel call-handling webhooks, stock analysis, and voice briefings."""

from __future__ import annotations

import base64
import hashlib
import hmac
import html
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import briefing, call_parser, db, stocks
from .config import Settings, get_settings

STATIC_DIR = Path(__file__).resolve().parent / "static"


def _settings_dep() -> Settings:
    return get_settings()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    db.init_db(settings.db_path, settings.default_watchlist)
    settings.briefings_dir.mkdir(parents=True, exist_ok=True)
    yield


app = FastAPI(
    title="Preet — AI Voice Call Assistant & Morning Briefing",
    version="1.0.0",
    lifespan=lifespan,
)


def _check_webhook_secret(request: Request, settings: Settings) -> None:
    if not settings.webhook_secret:
        return
    token = (
        request.headers.get("X-Webhook-Secret")
        or request.query_params.get("token")
        or ""
    )
    if not hmac.compare_digest(token, settings.webhook_secret):
        raise HTTPException(status_code=403, detail="Invalid webhook secret")


async def _verify_twilio_signature_if_enabled(request: Request, settings: Settings) -> None:
    if not settings.verify_twilio_signature:
        return
    if not settings.twilio_auth_token:
        raise HTTPException(status_code=500, detail="TWILIO_AUTH_TOKEN required for signature verification")
    signature = request.headers.get("X-Twilio-Signature", "")
    url = str(request.url)
    form_data = await request.form()
    data = url + "".join(f"{k}{form_data[k]}" for k in sorted(form_data.keys()))
    digest = hmac.new(
        settings.twilio_auth_token.encode("utf-8"),
        data.encode("utf-8"),
        hashlib.sha1,
    ).digest()
    expected = base64.b64encode(digest).decode("utf-8")
    if not hmac.compare_digest(expected, signature):
        raise HTTPException(status_code=403, detail="Invalid Twilio signature")


class SimulateCallRequest(BaseModel):
    caller_number: str = Field(default="+919876543210")
    transcript: str = Field(min_length=2, max_length=3000)
    provider: str = Field(default="simulated")


class WatchlistItemRequest(BaseModel):
    symbol: str = Field(min_length=1, max_length=24)
    label: str | None = Field(default=None, max_length=64)


class GenerateBriefingRequest(BaseModel):
    include_audio: bool = True
    include_stocks: bool = True
    calls_limit: int = Field(default=10, ge=1, le=50)
    voice: str | None = Field(default=None, description="Optional edge-tts voice ID")


class OutboundCallRequest(BaseModel):
    briefing_id: int | None = None
    to_number: str | None = None


if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/", response_class=HTMLResponse)
async def dashboard_home():
    index_path = STATIC_DIR / "index.html"
    if not index_path.exists():
        return HTMLResponse("<h1>Preet — AI Voice Assistant is running.</h1>")
    return HTMLResponse(index_path.read_text(encoding="utf-8"))


@app.get("/manifest.webmanifest")
async def pwa_manifest():
    manifest_path = STATIC_DIR / "manifest.webmanifest"
    if not manifest_path.exists():
        raise HTTPException(status_code=404, detail="Manifest not found")
    return FileResponse(manifest_path, media_type="application/manifest+json")


@app.get("/sw.js")
async def service_worker():
    sw_path = STATIC_DIR / "sw.js"
    if not sw_path.exists():
        raise HTTPException(status_code=404, detail="Service worker not found")
    return FileResponse(sw_path, media_type="application/javascript")


@app.get("/health")
async def health(settings: Settings = Depends(_settings_dep)):
    return {
        "status": "ok",
        "assistant_name": settings.assistant_name,
        "default_voice": settings.briefing_voice,
        "timezone": settings.timezone,
        "twilio_configured": bool(
            settings.twilio_account_sid and settings.twilio_auth_token and settings.twilio_phone_number
        ),
    }


# ---------------------------------------------------------------------------
# Twilio Call-Handling Webhooks
# ---------------------------------------------------------------------------
@app.post("/webhooks/twilio/voice")
async def twilio_incoming_voice(
    request: Request,
    settings: Settings = Depends(_settings_dep),
):
    """Answer incoming Twilio call in Hinglish and gather caller's speech details."""
    _check_webhook_secret(request, settings)
    await _verify_twilio_signature_if_enabled(request, settings)
    gather_url = html.escape(f"{settings.public_base_url}/webhooks/twilio/gather", quote=True)
    say_voice = html.escape(settings.twilio_say_voice, quote=True)
    lang = html.escape(settings.default_language, quote=True)
    assistant = html.escape(settings.assistant_name)
    twiml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        "<Response>"
        f'<Gather input="speech" language="{lang}" '
        f'speechTimeout="auto" action="{gather_url}" method="POST">'
        f'<Say voice="{say_voice}" language="{lang}">'
        f"Namaste! Main {assistant} bol rahi hoon, aapki AI assistant. Kripya apna naam, call karne ka kaaran, "
        "aur agar zaroori ho toh apna callback number bata dijiye."
        "</Say>"
        "</Gather>"
        f'<Say voice="{say_voice}" language="{lang}">'
        "Koi awaaz nahi mili. Kripya baad mein call karein. Dhanyavaad!"
        "</Say>"
        "</Response>"
    )
    return Response(content=twiml, media_type="application/xml")


@app.post("/webhooks/twilio/gather")
async def twilio_gather_speech(
    request: Request,
    settings: Settings = Depends(_settings_dep),
):
    """Capture caller speech transcript from Twilio, extract structured details, and store in SQLite."""
    _check_webhook_secret(request, settings)
    await _verify_twilio_signature_if_enabled(request, settings)
    form = dict(await request.form())
    transcript = str(form.get("SpeechResult") or "")
    caller_number = str(form.get("From") or "")
    call_sid = str(form.get("CallSid") or "")
    recording_url = str(form.get("RecordingUrl") or "")

    parsed = await call_parser.extract_caller_details(
        transcript=transcript,
        caller_number=caller_number,
        gemini_api_key=settings.gemini_api_key,
        openai_api_key=settings.openai_api_key,
    )
    db.save_call(
        settings.db_path,
        {
            "provider": "twilio",
            "provider_call_sid": call_sid,
            "caller_number": caller_number,
            "recording_url": recording_url,
            "transcript": transcript,
            "raw_payload": form,
            "status": "captured",
            **parsed,
        },
    )

    name = parsed.get("caller_name") or "ji"
    say_voice = html.escape(settings.twilio_say_voice, quote=True)
    lang = html.escape(settings.default_language, quote=True)
    ack_msg = html.escape(
        f"Dhanyavaad {name}. Maine aapki details note kar li hain aur jaldi hi aapko update milega."
    )
    twiml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'<Response><Say voice="{say_voice}" language="{lang}">{ack_msg}</Say><Hangup/></Response>'
    )
    return Response(content=twiml, media_type="application/xml")


@app.post("/webhooks/twilio/status")
async def twilio_status_callback(
    request: Request,
    settings: Settings = Depends(_settings_dep),
):
    _check_webhook_secret(request, settings)
    form = dict(await request.form())
    call_sid = str(form.get("CallSid") or "")
    call_status = str(form.get("CallStatus") or "completed")
    duration_raw = form.get("CallDuration")
    duration = int(duration_raw) if str(duration_raw or "").isdigit() else None
    recording_url = str(form.get("RecordingUrl") or "") or None
    updated = (
        db.update_call_status_by_sid(settings.db_path, call_sid, call_status, duration, recording_url)
        if call_sid
        else None
    )
    return {"ok": True, "updated": bool(updated)}


# ---------------------------------------------------------------------------
# Exotel Call-Details Webhook (India telephony)
# ---------------------------------------------------------------------------
@app.api_route("/webhooks/exotel/call", methods=["GET", "POST"])
async def exotel_call_webhook(
    request: Request,
    settings: Settings = Depends(_settings_dep),
):
    """Accept Exotel Passthru/Voicebot call details as JSON, form-data, or query params."""
    _check_webhook_secret(request, settings)
    payload: dict[str, Any] = dict(request.query_params)
    if request.method == "POST":
        ctype = request.headers.get("content-type", "")
        if "application/json" in ctype:
            body = await request.json()
            if isinstance(body, dict):
                payload.update(body)
        else:
            form = await request.form()
            payload.update(dict(form))

    caller_number = str(payload.get("CallFrom") or payload.get("From") or payload.get("caller_number") or "")
    call_sid = str(payload.get("CallSid") or payload.get("call_sid") or "")
    transcript = str(
        payload.get("Transcript")
        or payload.get("transcript")
        or payload.get("CustomField")
        or payload.get("notes")
        or ""
    )
    recording_url = str(payload.get("RecordingUrl") or payload.get("recording_url") or "")
    duration_raw = payload.get("DialCallDuration") or payload.get("CallDuration") or payload.get("duration")
    duration = int(duration_raw) if str(duration_raw or "").isdigit() else None
    status = str(payload.get("Status") or payload.get("DialCallStatus") or "captured")

    parsed = await call_parser.extract_caller_details(
        transcript=transcript,
        caller_number=caller_number,
        gemini_api_key=settings.gemini_api_key,
        openai_api_key=settings.openai_api_key,
    )
    saved = db.save_call(
        settings.db_path,
        {
            "provider": "exotel",
            "provider_call_sid": call_sid,
            "caller_number": caller_number,
            "recording_url": recording_url,
            "transcript": transcript,
            "duration_seconds": duration,
            "status": status,
            "raw_payload": payload,
            **parsed,
        },
    )
    return {"ok": True, "call": saved}


# ---------------------------------------------------------------------------
# Calls API
# ---------------------------------------------------------------------------
@app.get("/api/calls")
async def get_calls(
    limit: int = Query(default=50, ge=1, le=200),
    urgency: str | None = Query(default=None),
    settings: Settings = Depends(_settings_dep),
):
    return {"calls": db.list_calls(settings.db_path, limit=limit, urgency=urgency)}


@app.post("/api/calls/simulate")
async def simulate_call(
    body: SimulateCallRequest,
    settings: Settings = Depends(_settings_dep),
):
    parsed = await call_parser.extract_caller_details(
        transcript=body.transcript,
        caller_number=body.caller_number,
        gemini_api_key=settings.gemini_api_key,
        openai_api_key=settings.openai_api_key,
    )
    saved = db.save_call(
        settings.db_path,
        {
            "provider": body.provider,
            "caller_number": body.caller_number,
            "transcript": body.transcript,
            "status": "captured",
            "raw_payload": body.model_dump(),
            **parsed,
        },
    )
    return {"ok": True, "call": saved}


@app.delete("/api/calls/{call_id}")
async def remove_call(call_id: int, settings: Settings = Depends(_settings_dep)):
    deleted = db.delete_call(settings.db_path, call_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Call not found")
    return {"ok": True}


# ---------------------------------------------------------------------------
# Stocks & Watchlist API
# ---------------------------------------------------------------------------
@app.get("/api/watchlist")
async def get_watchlist(settings: Settings = Depends(_settings_dep)):
    return {"watchlist": db.list_watchlist(settings.db_path)}


@app.post("/api/watchlist")
async def add_to_watchlist(
    body: WatchlistItemRequest,
    settings: Settings = Depends(_settings_dep),
):
    item = db.add_watchlist_symbol(settings.db_path, body.symbol, body.label)
    return {"ok": True, "item": item}


@app.delete("/api/watchlist/{symbol}")
async def delete_from_watchlist(symbol: str, settings: Settings = Depends(_settings_dep)):
    deleted = db.remove_watchlist_symbol(settings.db_path, symbol)
    if not deleted:
        raise HTTPException(status_code=404, detail="Symbol not found")
    return {"ok": True}


@app.get("/api/stocks/analyze")
async def analyze_stocks_endpoint(
    symbols: str | None = Query(default=None, description="Optional comma-separated symbols"),
    settings: Settings = Depends(_settings_dep),
):
    if symbols:
        items = [{"symbol": s.strip().upper(), "label": s.strip().upper()} for s in symbols.split(",") if s.strip()]
    else:
        items = db.list_watchlist(settings.db_path)
    results = stocks.analyze_watchlist(items)
    return {"results": results}


# ---------------------------------------------------------------------------
# Morning Voice Briefing API ("Bol kar batana")
# ---------------------------------------------------------------------------
@app.get("/api/briefing/latest")
async def latest_briefing(settings: Settings = Depends(_settings_dep)):
    item = db.get_latest_briefing(settings.db_path)
    if not item:
        return {"briefing": None}
    if item.get("audio_filename"):
        item["audio_url"] = f"/api/briefing/audio/{item['audio_filename']}"
    return {"briefing": item}


@app.get("/api/briefings")
async def get_briefings_history(
    limit: int = Query(default=20, ge=1, le=100),
    settings: Settings = Depends(_settings_dep),
):
    items = db.list_briefings(settings.db_path, limit=limit)
    for item in items:
        if item.get("audio_filename"):
            item["audio_url"] = f"/api/briefing/audio/{item['audio_filename']}"
    return {"briefings": items}


@app.get("/api/briefing/voices")
async def list_briefing_voices(settings: Settings = Depends(_settings_dep)):
    return {
        "default_voice": settings.briefing_voice,
        "twilio_say_voice": settings.twilio_say_voice,
        "voices": briefing.AVAILABLE_VOICES,
    }


@app.post("/api/briefing/generate")
async def generate_briefing_endpoint(
    body: GenerateBriefingRequest,
    settings: Settings = Depends(_settings_dep),
):
    selected_voice = (body.voice or settings.briefing_voice).strip()
    if selected_voice not in briefing.AVAILABLE_VOICE_IDS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported voice '{selected_voice}'. Choose from: {sorted(briefing.AVAILABLE_VOICE_IDS)}",
        )

    recent_calls = db.list_calls(settings.db_path, limit=body.calls_limit)
    stock_items = db.list_watchlist(settings.db_path) if body.include_stocks else []
    stock_results = stocks.analyze_watchlist(stock_items) if stock_items else []

    content = briefing.build_briefing_content(
        calls=recent_calls,
        stock_analyses=stock_results,
        tz_name=settings.timezone,
        assistant_name=settings.assistant_name,
    )

    audio_filename = None
    tts_engine = None
    if body.include_audio:
        audio_filename, tts_engine = await briefing.synthesize_speech_mp3(
            content["spoken_text"],
            output_dir=settings.briefings_dir,
            voice=selected_voice,
            rate=settings.briefing_rate,
            pitch=settings.briefing_pitch,
        )

    saved = db.save_briefing(
        settings.db_path,
        {
            "script_text": content["script_text"],
            "spoken_text": content["spoken_text"],
            "audio_filename": audio_filename,
            "tts_engine": tts_engine,
            "calls_count": len(recent_calls),
            "stocks_count": len([s for s in stock_results if s.get("ok")]),
            "metadata": {
                "voice": selected_voice,
                "stocks_failed": [s["symbol"] for s in stock_results if not s.get("ok")],
            },
        },
    )
    if saved.get("audio_filename"):
        saved["audio_url"] = f"/api/briefing/audio/{saved['audio_filename']}"
    return {"ok": True, "briefing": saved}


@app.get("/api/briefing/audio/{filename}")
async def serve_briefing_audio(filename: str, settings: Settings = Depends(_settings_dep)):
    safe_name = Path(filename).name
    if safe_name != filename or not safe_name.endswith(".mp3"):
        raise HTTPException(status_code=400, detail="Invalid filename")
    path = settings.briefings_dir / safe_name
    if not path.exists():
        raise HTTPException(status_code=404, detail="Audio file not found")
    return FileResponse(path, media_type="audio/mpeg", filename=safe_name)


@app.get("/api/briefing/twiml/{briefing_id}")
async def briefing_twiml(briefing_id: int, settings: Settings = Depends(_settings_dep)):
    item = db.get_briefing(settings.db_path, briefing_id)
    if not item:
        raise HTTPException(status_code=404, detail="Briefing not found")
    audio_url = None
    if item.get("audio_filename"):
        audio_url = f"{settings.public_base_url}/api/briefing/audio/{item['audio_filename']}"
    xml = briefing.build_briefing_twiml(
        spoken_text=item["spoken_text"],
        audio_url=audio_url,
        language=settings.default_language,
        say_voice=settings.twilio_say_voice,
    )
    return Response(content=xml, media_type="application/xml")


@app.post("/api/briefing/call-me")
async def call_me_with_briefing(
    body: OutboundCallRequest,
    settings: Settings = Depends(_settings_dep),
):
    target_id = body.briefing_id
    if target_id is None:
        latest = db.get_latest_briefing(settings.db_path)
        if not latest:
            raise HTTPException(status_code=404, detail="Generate a briefing first")
        target_id = int(latest["id"])
    result = await briefing.trigger_outbound_briefing_call(
        settings=settings,
        briefing_id=target_id,
        to_number=body.to_number,
    )
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=result.get("error", "Unable to initiate call"))
    return result


def run_server() -> None:
    """Console entrypoint installed as `preet-server`."""
    import uvicorn

    settings = get_settings()
    uvicorn.run(
        "app.main:app",
        host=settings.app_host,
        port=settings.app_port,
    )
