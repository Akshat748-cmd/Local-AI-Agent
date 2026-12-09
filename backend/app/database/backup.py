"""CLI utility to create and restore hot SQLite backups on D: drive."""

import argparse
from datetime import datetime, timezone
from pathlib import Path

from app.config import get_settings
from app.database.engine import DatabaseManager, restore_database


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Backup or restore the Local AI Agent SQLite database."
    )
    parser.add_argument(
        "--restore",
        type=Path,
        default=None,
        help="Path to a backup .db file to restore onto the active database.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Destination path for a new backup (defaults to data/backups/agent-<timestamp>.db).",
    )
    args = parser.parse_args()

    settings = get_settings()
    db_path = Path(settings.resolve_database_path())

    if args.restore is not None:
        restored = restore_database(args.restore, db_path)
        print(f"Restored backup '{args.restore}' -> '{restored}'")
        return

    if args.output is not None:
        dest = args.output
    else:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        dest = db_path.parent / "backups" / f"agent-{stamp}.db"

    manager = DatabaseManager(db_path, busy_timeout_ms=settings.sqlite_busy_timeout_ms)
    try:
        created = manager.backup_to(dest)
        print(f"Created SQLite backup at '{created}'")
    finally:
        manager.dispose()


if __name__ == "__main__":
    main()
