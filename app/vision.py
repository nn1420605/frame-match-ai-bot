from __future__ import annotations

import base64
import json

import aiohttp

from app.models import ArtInsight


class VisionUnavailable(RuntimeError):
    """Raised when optional local vision analysis is unavailable."""


async def analyze_artwork(
    image_bytes: bytes,
    base_url: str,
    model: str,
    timeout_seconds: int = 120,
) -> ArtInsight:
    prompt = """Проанализируй изображение картины для подбора багета.
Верни только JSON с полями:
- style: один вариант из minimal, classic, accent;
- mood: 2-4 слова по-русски;
- temperature: warm, cool или neutral;
- summary: одно короткое предложение по-русски о стиле и палитре.
Не оценивай художественную ценность работы."""
    payload = {
        "model": model,
        "messages": [
            {
                "role": "user",
                "content": prompt,
                "images": [base64.b64encode(image_bytes).decode("ascii")],
            }
        ],
        "stream": False,
        "format": "json",
        "options": {"temperature": 0.1, "num_predict": 180},
        "keep_alive": "10m",
    }
    timeout = aiohttp.ClientTimeout(total=timeout_seconds)
    try:
        async with (
            aiohttp.ClientSession(timeout=timeout) as session,
            session.post(f"{base_url.rstrip('/')}/api/chat", json=payload) as response,
        ):
            response.raise_for_status()
            body = await response.json()
        parsed = json.loads(body["message"]["content"])
        style = parsed.get("style", "minimal")
        if style not in {"minimal", "classic", "accent"}:
            style = "minimal"
        return ArtInsight(
            style=style,
            mood=str(parsed.get("mood", "спокойное настроение"))[:80],
            temperature=str(parsed.get("temperature", "neutral"))[:20],
            summary=str(parsed.get("summary", ""))[:240],
        )
    except (aiohttp.ClientError, TimeoutError, KeyError, TypeError, ValueError) as exc:
        raise VisionUnavailable("Локальный vision-анализ недоступен") from exc
