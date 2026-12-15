"""Google Gemini REST client with JSON-schema output, budget, retries and usage tracking.

Gemini only ever returns *text that we validate*. It has no access to the database or broker.
"""
from __future__ import annotations

import json
import time
from datetime import datetime
from typing import Any, Dict, Optional, Tuple, Type
from zoneinfo import ZoneInfo

import httpx
from pydantic import BaseModel, ValidationError
from sqlalchemy.orm import Session

from ..ops import add_usage, usage_today
from ..settings import get_settings

API = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
PACIFIC = ZoneInfo("America/Los_Angeles")


class GeminiUnavailable(RuntimeError):
    pass


class GeminiBudgetExhausted(GeminiUnavailable):
    pass


class GeminiInvalidResponse(RuntimeError):
    def __init__(self, msg: str, raw: str = ""):
        super().__init__(msg)
        self.raw = raw


def pacific_day():
    return datetime.now(PACIFIC).date()


class GeminiClient:
    def __init__(self, api_key: Optional[str] = None, model: Optional[str] = None,
                 transport: Optional[httpx.BaseTransport] = None):
        s = get_settings()
        self.api_key = api_key or s.gemini_api_key
        self.model = model or s.gemini_model
        self.fallback_model = s.gemini_fallback_model  # used on the retry after an overload/timeout
        self.last_model: Optional[str] = None
        self._http = httpx.Client(timeout=httpx.Timeout(45.0, connect=10.0), transport=transport)

    def calls_today(self, db: Session) -> float:
        return usage_today(db, "gemini", "requests", day=pacific_day())

    def generate_json(self, db: Session, prompt: str, schema: Dict[str, Any], model_cls: Type[BaseModel],
                      daily_budget: int, system: Optional[str] = None, max_attempts: int = 2
                      ) -> Tuple[BaseModel, Dict[str, int]]:
        """Return a validated pydantic object. Raises GeminiUnavailable / GeminiInvalidResponse."""
        if not self.api_key:
            raise GeminiUnavailable("GEMINI_API_KEY not configured")
        last_err: Optional[Exception] = None
        raw_text = ""
        usage = {"prompt_tokens": 0, "output_tokens": 0}
        for attempt in range(max_attempts):
            if self.calls_today(db) >= daily_budget:
                raise GeminiBudgetExhausted(f"Daily Gemini budget of {daily_budget} calls reached (Pacific day)")
            body: Dict[str, Any] = {
                "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                "generationConfig": {"responseMimeType": "application/json", "responseSchema": schema,
                                     "temperature": 0.2},
            }
            if system:
                body["systemInstruction"] = {"parts": [{"text": system}]}
            model = (self.fallback_model if attempt > 0 and isinstance(last_err, GeminiUnavailable) and self.fallback_model
                     else self.model)
            self.last_model = model
            try:
                r = self._http.post(API.format(model=model), json=body,
                                    headers={"x-goog-api-key": self.api_key})
            except (httpx.TimeoutException, httpx.NetworkError) as e:
                add_usage(db, "gemini", "errors", 1, day=pacific_day())
                last_err = GeminiUnavailable(f"network error: {e.__class__.__name__}")
                time.sleep(1.5 * (attempt + 1))
                continue
            add_usage(db, "gemini", "requests", 1, day=pacific_day())
            if r.status_code == 429:
                add_usage(db, "gemini", "rate_limited", 1, day=pacific_day())
                raise GeminiUnavailable("Gemini rate limit / quota exceeded (429)")
            if r.status_code >= 500:
                last_err = GeminiUnavailable(f"Gemini server error {r.status_code}")
                time.sleep(1.5 * (attempt + 1))
                continue
            if r.status_code >= 400:
                raise GeminiUnavailable(f"Gemini request rejected {r.status_code}: {r.text[:300]}")
            data = r.json()
            meta = data.get("usageMetadata") or {}
            pt, ot = int(meta.get("promptTokenCount", 0)), int(meta.get("candidatesTokenCount", 0))
            usage["prompt_tokens"] += pt
            usage["output_tokens"] += ot
            add_usage(db, "gemini", "input_tokens", pt, day=pacific_day())
            add_usage(db, "gemini", "output_tokens", ot, day=pacific_day())
            try:
                raw_text = data["candidates"][0]["content"]["parts"][0]["text"]
            except (KeyError, IndexError, TypeError):
                last_err = GeminiInvalidResponse("Gemini returned no content (possibly blocked)", json.dumps(data)[:500])
                continue
            try:
                return model_cls.model_validate(json.loads(raw_text)), usage
            except (json.JSONDecodeError, ValidationError) as e:
                add_usage(db, "gemini", "invalid_responses", 1, day=pacific_day())
                last_err = GeminiInvalidResponse(f"Schema validation failed: {str(e)[:300]}", raw_text[:1000])
                continue
        if isinstance(last_err, Exception):
            raise last_err
        raise GeminiUnavailable("unknown Gemini failure")
