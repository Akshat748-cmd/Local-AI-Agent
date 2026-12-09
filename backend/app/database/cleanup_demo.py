"""Safe CLI utility to archive and remove prior verification/demo records without touching user startup."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
from pathlib import Path
import sqlite3

from app.config import get_settings
from app.database.engine import DatabaseManager


SYNTHETIC_NOTE_PREFIXES = (
    "20261201-103931-live-phase-6-note-",
    "20261201-111355-phase8-verify-",
    "20261201-111619-phase8-verify-",
    "20261201-111904-phase8-verify-",
)

SYNTHETIC_INSTRUCTION_MARKERS = (
    "data/demo",
    "sample_report.txt",
    "live_phase6_sample.txt",
    "phase8_verify_",
    "Analyze https://example.com using web.fetch_page",
    "Fetch and analyze https://example.com",
)

SYNTHETIC_CONVERSATION_TITLES = (
    "Reply with one short sentence confirming local run.",
    "Remember the code word SILVER42.",
    "Reply with exactly the single word READY.",
)


def cleanup_verification_records(*, dry_run: bool = False) -> dict[str, int]:
    """Identify and remove known verification/demo records after creating a hot SQLite backup."""
    settings = get_settings()
    resolved = settings.resolve_database_path()
    if resolved == ":memory:":
        return {"tasks_removed": 0, "conversations_removed": 0, "notes_removed": 0}
    db_path = Path(resolved).resolve()
    notes_dir = (Path(settings.workspace_root) / settings.notes_subdir).resolve()

    if not db_path.exists():
        return {"tasks_removed": 0, "conversations_removed": 0, "notes_removed": 0}

    db = DatabaseManager(db_path)
    try:
        conn = sqlite3.connect(str(db_path))
        conn.execute("PRAGMA foreign_keys=ON;")
        cur = conn.cursor()

        matching_task_ids = [
            row[0]
            for row in cur.execute("SELECT task_id, user_instruction, objective FROM tasks").fetchall()
            if any(
                marker in (row[1] or "") or marker in (row[2] or "")
                for marker in SYNTHETIC_INSTRUCTION_MARKERS
            )
            or (
                row[2] == "List data directory, read specified file, save summary note"
            )
        ]

        matching_conv_ids = [
            row[0]
            for row in cur.execute("SELECT conversation_id, title FROM conversations").fetchall()
            if (row[1] or "") in SYNTHETIC_CONVERSATION_TITLES
        ]

        matching_notes = [
            p
            for p in (notes_dir.iterdir() if notes_dir.exists() else [])
            if p.is_file() and p.name.startswith(SYNTHETIC_NOTE_PREFIXES)
        ]

        if dry_run:
            conn.close()
            return {
                "tasks_removed": len(matching_task_ids),
                "conversations_removed": len(matching_conv_ids),
                "notes_removed": len(matching_notes),
            }

        if matching_task_ids or matching_conv_ids:
            stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
            backup_path = db_path.parent / "backups" / f"pre-cleanup-{stamp}.db"
            conn.close()
            db.backup_to(backup_path)
            conn = sqlite3.connect(str(db_path))
            conn.execute("PRAGMA foreign_keys=ON;")
            cur = conn.cursor()

        for task_id in matching_task_ids:
            cur.execute("DELETE FROM tasks WHERE task_id = ?", (task_id,))
        for conv_id in matching_conv_ids:
            cur.execute("DELETE FROM conversations WHERE conversation_id = ?", (conv_id,))

        conn.commit()
        conn.close()

        notes_removed = 0
        for note_path in matching_notes:
            note_path.unlink(missing_ok=True)
            notes_removed += 1

        return {
            "tasks_removed": len(matching_task_ids),
            "conversations_removed": len(matching_conv_ids),
            "notes_removed": notes_removed,
        }
    finally:
        db.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Safely archive and remove synthetic verification/demo records."
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Report matching records without modifying SQLite or files.",
    )
    args = parser.parse_args()
    result = cleanup_verification_records(dry_run=args.dry_run)
    prefix = "[DRY-RUN]" if args.dry_run else "[CLEANUP]"
    print(
        f"{prefix} tasks={result['tasks_removed']}, "
        f"conversations={result['conversations_removed']}, "
        f"notes={result['notes_removed']}"
    )


if __name__ == "__main__":
    main()
