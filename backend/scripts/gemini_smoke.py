"""Manual smoke script to verify Gemini API connectivity.

Run from the backend/ directory after populating backend/.env:
    python scripts/gemini_smoke.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.ai.gemini_client import GeminiClient
from app.config import get_settings


def main() -> int:
    settings = get_settings()
    if not settings.ai_configured:
        print("GEMINI_API_KEY is not configured in backend/.env.")
        return 1
    client = GeminiClient(settings)
    reply = client.generate_text("Reply with exactly: Exply Gemini OK")
    print(f"Model: {settings.gemini_model}")
    print(f"Reply: {reply.strip()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
