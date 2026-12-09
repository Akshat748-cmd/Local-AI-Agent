"""CLI utility and reusable helper to create and restore hot SQLite backups."""

import argparse
from datetime import datetime, timezone
from pathlib import Path

from app.config import get_settings
from app.database.engine import DatabaseManager, restore_database


def create_sqlite_backup(
    db_manager: DatabaseManager,
    destination_path: str | Path,
) -> Path:
    """Create a WAL-safe hot SQLite backup via DatabaseManager.backup_to (sqlite3.Connection.backup)."""
    return db_manager.backup_to(destination_path)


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
        dest = Path(settings.backup_dir) / f"agent-{stamp}.db"

    manager = DatabaseManager(db_path, busy_timeout_ms=settings.sqlite_busy_timeout_ms)
    try:
        created = create_sqlite_backup(manager, dest)
        print(f"Created SQLite backup at '{created}'")
    finally:
        manager.dispose()


if __name__ == "__main__":
    main()
