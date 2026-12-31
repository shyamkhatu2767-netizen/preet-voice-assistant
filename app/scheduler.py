"""CLI runner for scheduled daily morning voice briefings (cron / systemd / Task Scheduler)."""

from __future__ import annotations

import argparse
import asyncio

from . import briefing, db, stocks
from .config import get_settings


async def run_daily_briefing(place_call: bool = False, skip_audio: bool = False) -> None:
    settings = get_settings()
    db.init_db(settings.db_path, settings.default_watchlist)

    recent_calls = db.list_calls(settings.db_path, limit=15)
    watchlist = db.list_watchlist(settings.db_path)
    stock_results = stocks.analyze_watchlist(watchlist)

    content = briefing.build_briefing_content(
        calls=recent_calls,
        stock_analyses=stock_results,
        tz_name=settings.timezone,
        assistant_name=settings.assistant_name,
    )

    audio_filename = None
    tts_engine = None
    if not skip_audio:
        audio_filename, tts_engine = await briefing.synthesize_speech_mp3(
            content["spoken_text"],
            output_dir=settings.briefings_dir,
            voice=settings.briefing_voice,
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
        },
    )

    print(saved["script_text"])
    if audio_filename:
        print(f"\n[Audio saved]: {settings.briefings_dir / audio_filename} via {tts_engine}")
    elif not skip_audio:
        print("\n[Audio]: Could not synthesize MP3; spoken script saved to database.")

    if place_call:
        result = await briefing.trigger_outbound_briefing_call(settings, briefing_id=int(saved["id"]))
        print(f"\n[Outbound call]: {result}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate daily morning voice briefing.")
    parser.add_argument(
        "--call",
        action="store_true",
        help="Also call USER_PHONE_NUMBER via Twilio to speak the briefing.",
    )
    parser.add_argument(
        "--no-audio",
        action="store_true",
        help="Skip MP3 TTS generation.",
    )
    args = parser.parse_args()
    asyncio.run(run_daily_briefing(place_call=args.call, skip_audio=args.no_audio))


if __name__ == "__main__":
    main()
