"""Serve the migrated test database and an optional filesystem-based test clock."""

import os
import sys
from datetime import datetime
from pathlib import Path

import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src/backend"))
from app.core.settings import get_settings
from app.scripts.reset_test import ensure_test_database
from app.services.common import database_now, get_clock


def main() -> None:
    url = ensure_test_database()
    os.environ.update(DATABASE_URL=url, MIGRATION_DATABASE_URL=url)
    get_settings.cache_clear()
    from app.main import app

    clock_file = os.getenv("COURTMATE_E2E_CLOCK_FILE")
    if clock_file:
        path = Path(clock_file)

        def test_clock():
            try:
                instant = datetime.fromisoformat(path.read_text().strip())
            except FileNotFoundError:
                return database_now
            if instant.utcoffset() is None:
                raise ValueError("The browser test clock must specify a timezone.")
            return lambda _: instant

        app.dependency_overrides[get_clock] = test_clock
    uvicorn.run(app, host="127.0.0.1", port=8000)


if __name__ == "__main__":
    main()
