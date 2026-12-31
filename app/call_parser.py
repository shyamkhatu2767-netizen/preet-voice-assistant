"""Extract structured caller details from Hindi, Hinglish, and English transcripts."""

from __future__ import annotations

import json
import re
from typing import Any

import httpx

NAME_PATTERNS = [
    re.compile(r"(?:my name is|this is|i am|i'm)\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)", re.IGNORECASE),
    re.compile(r"(?:mera naam|main|mai)\s+([A-Za-z]+(?:\s+[A-Za-z]+)?)\s+(?:bol raha|bol rahi|hoon|hu|hai)", re.IGNORECASE),
]

PHONE_PATTERN = re.compile(r"(?:\+?91[\s-]?)?([6-9]\d{9})\b|\b(\d{3}[\s-]\d{3}[\s-]\d{4})\b")

URGENT_KEYWORDS = (
    "urgent",
    "emergency",
    "asap",
    "immediately",
    "jaldi",
    "turant",
    "abhi",
    "zaroori",
    "important",
    "deadline",
    "today itself",
    "aaj hi",
)

INTENT_KEYWORDS = {
    "payment": ("payment", "invoice", "bill", "paisa", "paise", "refund", "transfer", "due"),
    "meeting": ("meeting", "appointment", "schedule", "slot", "reschedule", "milna", "kal"),
    "delivery": ("delivery", "order", "courier", "parcel", "shipment", "dispatch"),
    "support": ("issue", "problem", "error", "broken", "not working", "kharab", "complaint"),
    "sales": ("quote", "price", "rate", "purchase", "buy", "khareedna", "deal", "proposal"),
    "stock_query": ("stock", "share", "nifty", "sensex", "portfolio", "market"),
}


def extract_caller_details_rule_based(transcript: str, caller_number: str = "") -> dict[str, Any]:
    """Deterministic fallback parser for Hindi/Hinglish/English call transcripts."""
    text = (transcript or "").strip()
    lower = text.lower()

    caller_name = ""
    for pattern in NAME_PATTERNS:
        match = pattern.search(text)
        if match:
            candidate = match.group(1).strip()
            if candidate.lower() not in {"calling", "speaking", "here", "sir", "maam", "madam"}:
                caller_name = " ".join(part.capitalize() for part in candidate.split())
                break

    callback_number = caller_number
    phone_match = PHONE_PATTERN.search(text)
    if phone_match:
        raw_phone = phone_match.group(1) or phone_match.group(2)
        callback_number = re.sub(r"[\s-]", "", raw_phone)

    urgency = "high" if any(k in lower for k in URGENT_KEYWORDS) else "normal"

    intent = "general"
    for candidate_intent, keywords in INTENT_KEYWORDS.items():
        if any(k in lower for k in keywords):
            intent = candidate_intent
            break

    summary = text[:220] + ("..." if len(text) > 220 else "")
    if not summary:
        summary = "Caller ne koi voice message record nahi kiya."

    action_items: list[str] = []
    if urgency == "high":
        who = caller_name or callback_number or "caller"
        action_items.append(f"Priority callback: {who} ko turant wapas call karein.")
    elif callback_number:
        who = caller_name or callback_number
        action_items.append(f"Follow up with {who} ({callback_number}).")
    if intent == "payment":
        action_items.append("Payment / invoice status check karein.")
    elif intent == "meeting":
        action_items.append("Calendar slot verify karke meeting confirm karein.")
    elif intent == "delivery":
        action_items.append("Order/delivery tracking update share karein.")
    elif intent == "support":
        action_items.append("Reported issue ko investigate karke update dein.")

    return {
        "caller_name": caller_name,
        "callback_number": callback_number,
        "intent": intent,
        "urgency": urgency,
        "summary": summary,
        "action_items": action_items,
    }


async def extract_caller_details(
    transcript: str,
    caller_number: str = "",
    gemini_api_key: str = "",
    openai_api_key: str = "",
) -> dict[str, Any]:
    """Use optional LLM key if provided, otherwise fall back cleanly to deterministic parser."""
    baseline = extract_caller_details_rule_based(transcript, caller_number=caller_number)
    if not transcript.strip():
        return baseline

    prompt = (
        "Extract caller details from this Hindi/Hinglish/English phone transcript. "
        "Return ONLY valid JSON with keys: caller_name (string), callback_number (string), "
        "intent (one of: payment, meeting, delivery, support, sales, stock_query, general), "
        "urgency (high or normal), summary (concise 1-sentence Hinglish summary), "
        "action_items (array of short strings).\n\n"
        f"Caller number from telephony: {caller_number or 'unknown'}\n"
        f"Transcript: {transcript}"
    )

    try:
        if openai_api_key:
            async with httpx.AsyncClient(timeout=12.0) as client:
                resp = await client.post(
                    "https://api.openai.com/v1/chat/completions",
                    headers={"Authorization": f"Bearer {openai_api_key}"},
                    json={
                        "model": "gpt-4o-mini",
                        "response_format": {"type": "json_object"},
                        "messages": [{"role": "user", "content": prompt}],
                        "temperature": 0.1,
                    },
                )
                resp.raise_for_status()
                content = resp.json()["choices"][0]["message"]["content"]
                parsed = json.loads(content)
                return _merge_parsed(baseline, parsed)

        if gemini_api_key:
            url = (
                "https://generativelanguage.googleapis.com/v1beta/models/"
                "gemini-2.0-flash:generateContent"
            )
            async with httpx.AsyncClient(timeout=12.0) as client:
                resp = await client.post(
                    url,
                    params={"key": gemini_api_key},
                    json={
                        "contents": [{"parts": [{"text": prompt}]}],
                        "generationConfig": {"responseMimeType": "application/json"},
                    },
                )
                resp.raise_for_status()
                text = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
                parsed = json.loads(text)
                return _merge_parsed(baseline, parsed)
    except Exception:
        # Never fail a live telephony webhook because an optional LLM API errored.
        return baseline

    return baseline


def _merge_parsed(baseline: dict[str, Any], parsed: dict[str, Any]) -> dict[str, Any]:
    urgency = str(parsed.get("urgency", baseline["urgency"])).lower()
    if urgency not in {"high", "normal"}:
        urgency = baseline["urgency"]
    action_items = parsed.get("action_items")
    if not isinstance(action_items, list):
        action_items = baseline["action_items"]
    return {
        "caller_name": str(parsed.get("caller_name") or baseline["caller_name"]),
        "callback_number": str(parsed.get("callback_number") or baseline["callback_number"]),
        "intent": str(parsed.get("intent") or baseline["intent"]),
        "urgency": urgency,
        "summary": str(parsed.get("summary") or baseline["summary"]),
        "action_items": [str(item) for item in action_items if str(item).strip()],
    }
