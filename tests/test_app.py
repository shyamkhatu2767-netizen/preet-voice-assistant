from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from app import briefing, call_parser, db, stocks
from app.config import Settings
from app.main import _settings_dep, app


@pytest.fixture()
def test_settings(tmp_path: Path) -> Settings:
    db_path = tmp_path / "test.db"
    briefings_dir = tmp_path / "briefings"
    settings = Settings(
        public_base_url="https://example.ngrok.app",
        db_path=db_path,
        briefings_dir=briefings_dir,
        webhook_secret="",
        verify_twilio_signature=False,
        default_watchlist=["^NSEI", "RELIANCE.NS"],
    )
    db.init_db(db_path, settings.default_watchlist)
    app.dependency_overrides[_settings_dep] = lambda: settings
    yield settings
    app.dependency_overrides.clear()


def test_rule_based_call_parser_hinglish():
    text = "Mera naam Rajesh Sharma bol raha hoon, payment invoice urgent hai, please callback 9876543210"
    result = call_parser.extract_caller_details_rule_based(text, caller_number="+919900000000")
    assert result["caller_name"] == "Rajesh Sharma"
    assert result["callback_number"] == "9876543210"
    assert result["intent"] == "payment"
    assert result["urgency"] == "high"
    assert len(result["action_items"]) >= 1


def test_stock_indicator_math():
    closes = [100 + i * 0.8 for i in range(60)]
    volumes = [1000] * 19 + [1500]
    res = stocks.analyze_price_series("RELIANCE.NS", closes, volumes=volumes)
    assert res["ok"] is True
    assert res["signal"] == "Bullish"
    assert res["rsi14"] == 100.0
    assert res["volume_ratio"] == 1.5
    assert res["currency"] == "INR"
    assert "Reliance" in res["spoken_line"]


def test_twilio_incoming_and_gather_webhooks(test_settings: Settings):
    client = TestClient(app)

    r_voice = client.post("/webhooks/twilio/voice")
    assert r_voice.status_code == 200
    assert "application/xml" in r_voice.headers["content-type"]
    assert "<Gather" in r_voice.text
    assert "Main Preet bol rahi hoon" in r_voice.text
    assert "Polly.Aditi" in r_voice.text
    assert "/webhooks/twilio/gather" in r_voice.text

    r_gather = client.post(
        "/webhooks/twilio/gather",
        data={
            "CallSid": "CA123456",
            "From": "+919811112222",
            "SpeechResult": "My name is Anita Verma, urgent meeting reschedule call back 9822233344",
        },
    )
    assert r_gather.status_code == 200
    assert "Anita Verma" in r_gather.text

    r_status = client.post(
        "/webhooks/twilio/status",
        data={"CallSid": "CA123456", "CallStatus": "completed", "CallDuration": "42"},
    )
    assert r_status.status_code == 200
    assert r_status.json()["updated"] is True

    calls = client.get("/api/calls").json()["calls"]
    assert len(calls) == 1
    assert calls[0]["caller_name"] == "Anita Verma"
    assert calls[0]["intent"] == "meeting"
    assert calls[0]["urgency"] == "high"
    assert calls[0]["duration_seconds"] == 42


def test_exotel_webhook_json_and_form(test_settings: Settings):
    client = TestClient(app)

    r_json = client.post(
        "/webhooks/exotel/call",
        json={
            "CallSid": "EX001",
            "CallFrom": "+919988776655",
            "Transcript": "Order delivery delayed hai, please update.",
        },
    )
    assert r_json.status_code == 200
    call = r_json.json()["call"]
    assert call["provider"] == "exotel"
    assert call["intent"] == "delivery"

    r_form = client.post(
        "/webhooks/exotel/call",
        data={
            "CallSid": "EX002",
            "CallFrom": "+919900112233",
            "CustomField": "Stock query regarding Nifty",
        },
    )
    assert r_form.status_code == 200
    assert r_form.json()["call"]["intent"] == "stock_query"


def test_watchlist_crud(test_settings: Settings):
    client = TestClient(app)
    initial = client.get("/api/watchlist").json()["watchlist"]
    assert {x["symbol"] for x in initial} == {"^NSEI", "RELIANCE.NS"}

    r_add = client.post("/api/watchlist", json={"symbol": "tcs.ns", "label": "TCS"})
    assert r_add.status_code == 200
    assert r_add.json()["item"]["symbol"] == "TCS.NS"

    r_del = client.delete("/api/watchlist/TCS.NS")
    assert r_del.status_code == 200
    assert client.delete("/api/watchlist/MISSING").status_code == 404


def test_voices_endpoint_defaults_to_female(test_settings: Settings):
    client = TestClient(app)
    resp = client.get("/api/briefing/voices")
    assert resp.status_code == 200
    data = resp.json()
    assert data["default_voice"] == "hi-IN-SwaraNeural"
    assert data["twilio_say_voice"] == "Polly.Aditi"
    voice_ids = {v["id"] for v in data["voices"]}
    assert {"hi-IN-SwaraNeural", "en-IN-NeerjaExpressiveNeural", "hi-IN-MadhurNeural"}.issubset(voice_ids)


def test_generate_briefing_and_twiml(test_settings: Settings):
    client = TestClient(app)
    client.post(
        "/api/calls/simulate",
        json={
            "caller_number": "+919876543210",
            "transcript": "Mera naam Vivek bol raha hoon, urgent payment due hai.",
        },
    )

    mock_stock = [
        stocks.analyze_price_series("^NSEI", [22000 + i * 25 for i in range(60)])
    ]
    mock_tts = AsyncMock(return_value=("briefing_test.mp3", "edge-tts (hi-IN-SwaraNeural)"))
    with (
        patch("app.main.stocks.analyze_watchlist", return_value=mock_stock),
        patch("app.main.briefing.synthesize_speech_mp3", new=mock_tts),
    ):
        resp = client.post(
            "/api/briefing/generate",
            json={"include_audio": True, "include_stocks": True, "voice": "hi-IN-SwaraNeural"},
        )

    assert resp.status_code == 200
    assert mock_tts.call_args.kwargs["voice"] == "hi-IN-SwaraNeural"
    assert mock_tts.call_args.kwargs["rate"] == "-4%"
    assert mock_tts.call_args.kwargs["pitch"] == "+2Hz"
    b = resp.json()["briefing"]
    assert b["calls_count"] == 1
    assert b["stocks_count"] == 1
    assert "Main Preet bol rahi hoon" in b["spoken_text"]
    assert "Vivek" in b["spoken_text"]
    assert "Nifty 50" in b["spoken_text"]
    assert b["audio_url"] == "/api/briefing/audio/briefing_test.mp3"

    history = client.get("/api/briefings").json()["briefings"]
    assert len(history) == 1
    assert history[0]["audio_url"] == "/api/briefing/audio/briefing_test.mp3"

    twiml_resp = client.get(f"/api/briefing/twiml/{b['id']}")
    assert twiml_resp.status_code == 200
    assert "<Play>https://example.ngrok.app/api/briefing/audio/briefing_test.mp3</Play>" in twiml_resp.text
    assert "Polly.Aditi" in twiml_resp.text

    bad_voice = client.post("/api/briefing/generate", json={"include_audio": False, "voice": "invalid-voice"})
    assert bad_voice.status_code == 400


def test_pwa_assets_and_health(test_settings: Settings):
    client = TestClient(app)
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["assistant_name"] == "Preet"
    assert health.json()["default_voice"] == "hi-IN-SwaraNeural"

    manifest = client.get("/manifest.webmanifest")
    assert manifest.status_code == 200
    assert manifest.json()["short_name"] == "Preet"

    sw = client.get("/sw.js")
    assert sw.status_code == 200
    assert "preet-app-shell-v1" in sw.text

    icon = client.get("/static/icon.svg")
    assert icon.status_code == 200
    assert "<svg" in icon.text


def test_build_briefing_content_empty_data():
    content = briefing.build_briefing_content(calls=[], stock_analyses=[])
    assert "Main Preet bol rahi hoon" in content["spoken_text"]
    assert "koi nayi call" in content["spoken_text"].lower()
    assert "investment advice nahi" in content["spoken_text"].lower()
