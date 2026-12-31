"""Idempotently seed misconception_types, exercises, and exercise_keys into Supabase.

Requires SUPABASE_URL and SUPABASE_SECRET_KEY in backend/.env.
Run from backend/: python scripts/seed_db.py
"""

import json
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.config import get_settings  # noqa: E402

SEED_DIR = ROOT / "seed"


def main() -> int:
    settings = get_settings()
    if not settings.supabase_configured:
        print("Supabase is not configured in backend/.env.")
        return 1

    base_url = settings.supabase_url.rstrip("/")
    headers = {
        "apikey": settings.supabase_secret_key,
        "Authorization": f"Bearer {settings.supabase_secret_key}",
        "Content-Type": "application/json",
        "Prefer": "resolution=merge-duplicates,return=minimal",
    }

    misconceptions = json.loads((SEED_DIR / "misconceptions.json").read_text(encoding="utf-8"))
    exercises = json.loads((SEED_DIR / "exercises.json").read_text(encoding="utf-8"))

    with httpx.Client(timeout=20.0) as client:
        r_mis = client.post(
            f"{base_url}/rest/v1/misconception_types",
            headers=headers,
            json=misconceptions,
        )
        r_mis.raise_for_status()
        print(f"Seeded {len(misconceptions)} misconception_types.")

        ex_rows = [
            {
                "id": ex["id"],
                "owner_id": None,
                "concept_code": ex["concept_code"],
                "type": ex["type"],
                "difficulty": ex["difficulty"],
                "prompt": ex["prompt"],
                "source": "seed",
            }
            for ex in exercises
        ]
        r_ex = client.post(
            f"{base_url}/rest/v1/exercises",
            headers=headers,
            json=ex_rows,
        )
        r_ex.raise_for_status()
        print(f"Seeded {len(ex_rows)} exercises.")

        key_rows = [
            {
                "exercise_id": ex["id"],
                "answer_key": ex["answer_key"],
            }
            for ex in exercises
        ]
        r_key = client.post(
            f"{base_url}/rest/v1/exercise_keys",
            headers=headers,
            json=key_rows,
        )
        r_key.raise_for_status()
        print(f"Seeded {len(key_rows)} exercise_keys.")

    print("Seed complete.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
