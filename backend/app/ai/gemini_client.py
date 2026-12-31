from typing import Protocol

from google import genai
from google.genai import types

from app.config import Settings
from app.errors import AppError


class AIClient(Protocol):
    def generate_text(self, prompt: str, temperature: float = 0.2) -> str: ...


class GeminiClient:
    def __init__(self, settings: Settings) -> None:
        if not settings.ai_configured:
            raise AppError(
                503,
                "AI_UNAVAILABLE",
                "AI features aren't set up yet. Check your Exply setup and try again.",
            )
        self._model = settings.gemini_model
        self._timeout_ms = int(settings.ai_timeout_seconds * 1000)
        self._client = genai.Client(
            api_key=settings.gemini_api_key,
            http_options=types.HttpOptions(timeout=self._timeout_ms),
        )

    def generate_text(self, prompt: str, temperature: float = 0.2) -> str:
        try:
            response = self._client.models.generate_content(
                model=self._model,
                contents=prompt,
                config=types.GenerateContentConfig(temperature=temperature),
            )
        except Exception as exc:
            message = str(exc).lower()
            if "429" in message or "quota" in message or "rate limit" in message:
                raise AppError(
                    429,
                    "AI_QUOTA",
                    "The AI is busy right now. Please try again in a minute.",
                    retry_after=60,
                ) from exc
            raise AppError(
                503,
                "AI_UNAVAILABLE",
                "Exply couldn't reach the AI right now. Try again in a moment.",
            ) from exc

        text = getattr(response, "text", None)
        if not text:
            raise AppError(
                503, "AI_UNAVAILABLE", "Exply didn't get a response. Please try again."
            )
        return text
