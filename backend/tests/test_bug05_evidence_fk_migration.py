import sqlite3
from pathlib import Path

import pytest

MIGRATION_PATH = (
    Path(__file__).resolve().parents[2]
    / "supabase"
    / "migrations"
    / "006_evidence_exercise_fk.sql"
)


def test_migration_006_structure_and_safety_guards() -> None:
    sql = MIGRATION_PATH.read_text(encoding="utf-8")
    lower = sql.lower()

    # Must verify column type, check for orphans without mutating data,
    # check pg_constraint for idempotency, and preserve ON DELETE SET NULL.
    assert "v_col_type <> 'uuid'" in lower
    assert "v_orphan_count > 0" in lower
    assert "delete from" not in lower
    assert "update public.evidence" not in lower
    assert "pg_constraint" in lower
    assert "if not v_fk_exists then" in lower
    assert "add constraint evidence_exercise_id_fk" in lower
    assert "foreign key (exercise_id)" in lower
    assert "references public.exercises (id)" in lower
    assert "on delete set null" in lower


def test_evidence_exercise_fk_semantics_with_sqlite_fk_enforcement() -> None:
    """Verify intended relational semantics: valid ref, invalid ref rejected, ON DELETE SET NULL."""
    conn = sqlite3.connect(":memory:")
    try:
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute(
            "CREATE TABLE exercises (id TEXT PRIMARY KEY);"
        )
        conn.execute(
            """
            CREATE TABLE evidence (
              id TEXT PRIMARY KEY,
              exercise_id TEXT NULL,
              FOREIGN KEY (exercise_id) REFERENCES exercises (id) ON DELETE SET NULL
            );
            """
        )

        # Valid exercise reference succeeds
        conn.execute("INSERT INTO exercises (id) VALUES ('ex-1');")
        conn.execute("INSERT INTO evidence (id, exercise_id) VALUES ('ev-1', 'ex-1');")
        # NULL exercise_id remains valid for non-exercise evidence (exposure/dialogue)
        conn.execute("INSERT INTO evidence (id, exercise_id) VALUES ('ev-null', NULL);")

        # Invalid exercise reference is rejected
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("INSERT INTO evidence (id, exercise_id) VALUES ('ev-bad', 'missing');")

        # Deleting the exercise sets evidence.exercise_id to NULL while keeping the row intact
        conn.execute("DELETE FROM exercises WHERE id = 'ex-1';")
        rows = dict(conn.execute("SELECT id, exercise_id FROM evidence;").fetchall())
        assert rows == {"ev-1": None, "ev-null": None}
    finally:
        conn.close()
