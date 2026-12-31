"""Morning voice briefing builder, TTS audio generator, and outbound Twilio call helper."""

from __future__ import annotations

import asyncio
import html
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx

from .config import Settings

AVAILABLE_VOICES: list[dict[str, str]] = [
    {
        "id": "hi-IN-SwaraNeural",
        "label": "Swara (Female — Hindi, Sweet)",
        "gender": "Female",
        "locale": "hi-IN",
    },
    {
        "id": "en-IN-NeerjaExpressiveNeural",
        "label": "Neerja Expressive (Female — Indian English, Warm)",
        "gender": "Female",
        "locale": "en-IN",
    },
    {
        "id": "en-IN-NeerjaNeural",
        "label": "Neerja (Female — Indian English)",
        "gender": "Female",
        "locale": "en-IN",
    },
    {
        "id": "hi-IN-MadhurNeural",
        "label": "Madhur (Male — Hindi)",
        "gender": "Male",
        "locale": "hi-IN",
    },
    {
        "id": "en-IN-PrabhatNeural",
        "label": "Prabhat (Male — Indian English)",
        "gender": "Male",
        "locale": "en-IN",
    },
]
AVAILABLE_VOICE_IDS = {v["id"] for v in AVAILABLE_VOICES}


def format_ist_heading(tz_name: str = "Asia/Kolkata") -> tuple[str, str]:
    now = datetime.now(ZoneInfo(tz_name))
    return now.strftime("%d %B %Y"), now.strftime("%I:%M %p")


def build_briefing_content(
    calls: list[dict[str, Any]],
    stock_analyses: list[dict[str, Any]],
    tz_name: str = "Asia/Kolkata",
    assistant_name: str = "Preet",
) -> dict[str, str]:
    """Build both structured Markdown briefing text and natural Hinglish spoken text."""
    date_str, time_str = format_ist_heading(tz_name)

    urgent_calls = [c for c in calls if c.get("urgency") == "high"]
    valid_stocks = [s for s in stock_analyses if s.get("ok")]
    failed_stocks = [s for s in stock_analyses if not s.get("ok")]

    # Markdown script for display
    md_lines = [
        f"# {assistant_name} Morning Briefing — {date_str} ({time_str} IST)",
        "",
        "## Calls Summary",
    ]
    if not calls:
        md_lines.append("- Pichle session mein koi nayi call capture nahi hui.")
    else:
        md_lines.append(f"- Total captured calls: **{len(calls)}** (Urgent: **{len(urgent_calls)}**)")
        for call in calls[:5]:
            who = call.get("caller_name") or call.get("caller_number") or "Unknown caller"
            badge = "URGENT" if call.get("urgency") == "high" else call.get("intent", "general")
            md_lines.append(f"- **[{badge}] {who}**: {call.get('summary', '')}")

    md_lines.extend(["", "## Stock Market Snapshot"])
    if not valid_stocks:
        md_lines.append("- Live market data abhi fetch nahi ho paya.")
    else:
        for s in valid_stocks:
            sign = "+" if s["day_change_pct"] >= 0 else ""
            rsi_text = f" | RSI {s['rsi14']}" if s.get("rsi14") is not None else ""
            md_lines.append(
                f"- **{s['name']} (`{s['symbol']}`)**: {s['price']} ({sign}{s['day_change_pct']}%) "
                f"— {s['signal']}{rsi_text}"
            )
    if failed_stocks:
        failed_names = ", ".join(s["symbol"] for s in failed_stocks)
        md_lines.append(f"- Data unavailable: `{failed_names}`")

    md_lines.extend(
        [
            "",
            "_Disclaimer: Yeh briefing sirf informational research ke liye hai, financial advice nahi._",
        ]
    )

    # Spoken Hinglish script optimized for TTS ("Bol kar batana")
    spoken_parts = [
        f"Good morning! Main {assistant_name} bol rahi hoon. "
        f"Aaj {date_str} hai, aur abhi samay hua hai {time_str}. Yeh aapki daily morning briefing hai."
    ]

    if not calls:
        spoken_parts.append("Calls section mein, pichle 24 ghante mein koi nayi call record nahi hui hai.")
    else:
        spoken_parts.append(
            f"Calls section mein total {len(calls)} calls aayi hain, jinmein se {len(urgent_calls)} urgent hain."
        )
        priority_list = urgent_calls + [c for c in calls if c.get("urgency") != "high"]
        for call in priority_list[:3]:
            who = call.get("caller_name") or call.get("caller_number") or "ek caller"
            prefix = "Urgent call" if call.get("urgency") == "high" else "Call"
            summary = (call.get("summary") or "").replace('"', "")
            spoken_parts.append(f"{prefix} from {who}: {summary}")

    if valid_stocks:
        spoken_parts.append("Ab stock market ka update sunte hain.")
        for s in valid_stocks[:6]:
            spoken_parts.append(s["spoken_line"])
    elif failed_stocks:
        spoken_parts.append(
            "Maaf kijiye, abhi live stock market data fetch nahi ho paya. Kripya internet ya symbols check karein."
        )

    spoken_parts.append(
        "Dhyan rahe, yeh stock update sirf jankari ke liye hai, kisi tarah ki investment advice nahi. "
        "Aapka din shubh ho!"
    )

    return {
        "script_text": "\n".join(md_lines),
        "spoken_text": " ".join(spoken_parts),
    }


async def synthesize_speech_mp3(
    text: str,
    output_dir: Path,
    voice: str = "hi-IN-SwaraNeural",
    rate: str = "-4%",
    pitch: str = "+2Hz",
) -> tuple[str | None, str]:
    """Generate an MP3 briefing using edge-tts first, falling back to gTTS."""
    output_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"briefing_{stamp}.mp3"
    out_path = output_dir / filename

    try:
        import edge_tts

        communicate = edge_tts.Communicate(text=text, voice=voice, rate=rate, pitch=pitch)
        await communicate.save(str(out_path))
        if out_path.exists() and out_path.stat().st_size > 0:
            return filename, f"edge-tts ({voice})"
    except Exception:
        pass

    try:
        from gtts import gTTS

        def _render_gtts() -> None:
            tts = gTTS(text=text, lang="hi", slow=False)
            tts.save(str(out_path))

        await asyncio.to_thread(_render_gtts)
        if out_path.exists() and out_path.stat().st_size > 0:
            return filename, "gTTS (hi)"
    except Exception:
        pass

    return None, "browser-speech-fallback"


def build_briefing_twiml(
    spoken_text: str,
    audio_url: str | None = None,
    language: str = "hi-IN",
    say_voice: str = "Polly.Aditi",
) -> str:
    """Create Twilio TwiML XML that plays the generated MP3 or speaks the briefing text."""
    safe_voice = html.escape(say_voice, quote=True)
    if audio_url:
        safe_url = html.escape(audio_url, quote=True)
        body = f"<Play>{safe_url}</Play>"
    else:
        safe_text = html.escape(spoken_text)
        body = f'<Say voice="{safe_voice}" language="{html.escape(language, quote=True)}">{safe_text}</Say>'
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'<Response>{body}<Pause length="1"/><Say voice="{safe_voice}" language="{html.escape(language, quote=True)}">'
        "Dhanyavaad. Aapka din shubh ho!"
        "</Say></Response>"
    )


async def trigger_outbound_briefing_call(
    settings: Settings,
    briefing_id: int,
    to_number: str | None = None,
) -> dict[str, Any]:
    """Place an outbound voice call via Twilio REST API to read the morning briefing aloud."""
    destination = (to_number or settings.user_phone_number).strip()
    if not (
        settings.twilio_account_sid
        and settings.twilio_auth_token
        and settings.twilio_phone_number
        and destination
    ):
        return {
            "ok": False,
            "error": (
                "Twilio credentials or USER_PHONE_NUMBER missing. "
                "Set TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, TWILIO_PHONE_NUMBER, and USER_PHONE_NUMBER in .env."
            ),
        }

    twiml_url = f"{settings.public_base_url}/api/briefing/twiml/{briefing_id}"
    api_url = (
        f"https://api.twilio.com/2010-04-01/Accounts/"
        f"{settings.twilio_account_sid}/Calls.json"
    )
    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.post(
            api_url,
            auth=(settings.twilio_account_sid, settings.twilio_auth_token),
            data={
                "To": destination,
                "From": settings.twilio_phone_number,
                "Url": twiml_url,
                "Method": "GET",
            },
        )
        resp.raise_for_status()
        data = resp.json()
        return {
            "ok": True,
            "call_sid": data.get("sid"),
            "status": data.get("status"),
            "to": destination,
        }
