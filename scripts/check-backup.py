"""Exercise the real backup CLI against a fresh, disposable Compose project."""

import hashlib
import json
import os
import re
import socket
import subprocess
import sys
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import httpx
from fastapi.testclient import TestClient
from firebase_admin import auth
from sqlalchemy import select, text
from sqlalchemy.orm import Session

REPO = Path(__file__).resolve().parents[1]
BACKEND = REPO / "src/backend"
sys.path.insert(0, str(BACKEND))
from app.core.auth import firebase_app  # noqa: E402
from app.core.settings import get_settings  # noqa: E402
from app.db.models import Base, User  # noqa: E402
from app.db.readiness import check_schema, required_heads  # noqa: E402
from app.db.session import build_engine  # noqa: E402
from app.scripts.demo_seed import (  # noqa: E402
    fixture_id,
    read_catalog,
    seed_catalog,
    validate_target,
)
from app.scripts.demo_verify import verify_catalog  # noqa: E402
from app.scripts.reset_test import ensure_test_database  # noqa: E402
from app.services.common import database_now, playing_date  # noqa: E402


def run(args, *, cwd=REPO, expected_error=None, **overrides) -> str:
    result = subprocess.run(
        args, cwd=cwd, env={**os.environ, **overrides}, capture_output=True, text=True
    )
    if expected_error:
        if result.returncode and expected_error in result.stderr:
            return ""
    elif result.returncode == 0:
        return result.stdout.strip()
    raise RuntimeError(f"Unexpected result from {args[0]} ({result.returncode}).")


def inspect(session: Session) -> dict:
    check_schema(session.connection())
    tables = {}
    for table in Base.metadata.sorted_tables:
        rows = [
            tuple(row)
            for row in session.execute(
                select(table).order_by(*table.primary_key.columns)
            )
        ]
        encoded = json.dumps(
            rows, default=str, ensure_ascii=False, sort_keys=True
        ).encode()
        tables[table.name] = {
            "rows": len(rows),
            "sha256": hashlib.sha256(encoded).hexdigest(),
        }
    constraints = session.execute(
        text("""
        SELECT conrelid::regclass::text, conname, pg_get_constraintdef(oid)
        FROM pg_constraint WHERE connamespace = 'public'::regnamespace
          AND contype IN ('p', 'f', 'u', 'x', 'c')
          AND conname <> 'restore_probe_court'
        ORDER BY 1, 2
    """)
    ).all()
    # PostgreSQL can reparse a CHECK cast on a varchar array as the same cast
    # on each element after pg_dump. Compare those equivalent definitions.
    definitions = []
    for table, name, definition in constraints:
        normalized = re.sub(r"\(ARRAY\[(.*?)\]\)::text\[\]", r"ARRAY[\1]", definition)
        normalized = re.sub(
            r"\(('[^']*')::character varying\)::text", r"\1::text", normalized
        )
        normalized = re.sub(r"('[^']*')::character varying", r"\1::text", normalized)
        definitions.append((table, name, normalized))
    return {"tables": tables, "constraints": definitions}


def assert_same_snapshot(expected: dict, actual: dict) -> None:
    changed = [
        name
        for name, rows in expected["tables"].items()
        if rows != actual["tables"][name]
    ]
    assert not changed, f"Snapshot differs in {', '.join(changed)}."
    difference = set(expected["constraints"]) ^ set(actual["constraints"])
    names = sorted({row[1] for row in difference})
    assert not difference, f"Constraint definitions differ for {names}."


def sign_in(session: Session, key: str, marker: str, subjects: list[str]) -> dict:
    account = session.get(User, fixture_id(key))
    uid, email, password = (
        f"courtmate-catalog-{key}-{marker}",
        f"{key}-{marker}@courtmate.test",
        uuid4().hex,
    )
    provider = firebase_app()
    auth.create_user(uid=uid, email=email, password=password, app=provider)
    subjects.append(uid)
    settings = get_settings()
    response = httpx.post(
        f"http://{settings.firebase_auth_emulator_host}/identitytoolkit.googleapis.com/v1/accounts:signInWithPassword",
        params={"key": "demo-key"},
        json={"email": email, "password": password, "returnSecureToken": True},
    )
    assert response.status_code == 200
    account.firebase_uid = uid
    account.registration_email = email
    return {"Authorization": f"Bearer {response.json()['idToken']}"}


def usable(url: str, ids, owner: dict, player: dict, day: str) -> None:
    os.environ.update(DATABASE_URL=url, MIGRATION_DATABASE_URL=url)
    get_settings.cache_clear()
    from app.main import app

    with TestClient(app) as api:
        assert api.get("/health").json()["status"] == "ok"
        assert api.get("/ready").json() == {"status": "ready", "database": "ok"}
        slots = api.get(f"/api/courts/{ids[0]}/availability", params={"date": day})
        assert slots.status_code == 200
        assert {row["status"] for row in slots.json()["slots"]} >= {
            "AVAILABLE",
            "BOOKED",
            "BLOCKED",
        }
        history = api.get("/api/bookings", headers=player)
        assert history.status_code == 200 and history.json()[0]["slots"]
        history = api.get("/api/owner/bookings", headers=owner)
        assert history.status_code == 200 and history.json()[0]["player_contact"]
        rooms = api.get("/api/rooms", params={"summary": "true"})
        assert rooms.status_code == 200
        for room in (row for row in rooms.json() if row["status"] == "OPEN"):
            path = f"/api/rooms/{room['id']}"
            membership = api.get(f"{path}/membership", headers=player)
            assert membership.status_code == 200
            if membership.json()["is_member"]:
                continue
            joined = api.post(f"{path}/join", headers=player)
            assert joined.status_code == 200
            assert joined.json()["member_count"] == room["member_count"] + 1
            return
        raise AssertionError("A restored open room must accept a new member.")


def round_trip(base: str, dump: Path, marker: str, subjects: list[str]) -> dict:
    source = f"{base}/courtmate_demo_backup_test"
    target = f"{base}/courtmate_restore_test"
    os.environ["TEST_DATABASE_URL"] = source
    get_settings.cache_clear()
    ensure_test_database()
    os.environ.update(
        DATABASE_URL=source, MIGRATION_DATABASE_URL=source, TEST_DATABASE_URL=target
    )
    get_settings.cache_clear()
    validate_target(get_settings())
    run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND)
    engine = build_engine(source)
    with Session(engine) as session:
        catalog = read_catalog()
        now = database_now(session)
        origin = "http://localhost:5173"
        ids = seed_catalog(session, catalog, origin, now)
        session.commit()
        first = inspect(session)
        assert ids == seed_catalog(session, catalog, origin, now)
        session.commit()
        assert_same_snapshot(first, inspect(session))
        player = sign_in(session, "player-01", marker, subjects)
        owner = sign_in(session, "owner-01", marker, subjects)
        session.commit()
        baseline = inspect(session)
        version = session.scalar(text("SHOW server_version"))
    engine.dispose()
    print("Demo catalogue seeded twice with identical rows.", flush=True)

    export = [
        sys.executable,
        "-m",
        "app.scripts.database_backup",
        "export",
        "--file",
        str(dump),
    ]
    restore = [
        sys.executable,
        "-m",
        "app.scripts.database_backup",
        "restore-test",
        "--file",
        str(dump),
    ]
    run(export, cwd=BACKEND)
    assert dump.stat().st_size > 0 and dump.stat().st_mode & 0o777 == 0o600
    checksum = hashlib.sha256(dump.read_bytes()).hexdigest()
    failed = {"cwd": BACKEND, "expected_error": "Database tool failed."}
    run(export, **failed, MIGRATION_DATABASE_URL=f"{base}/missing_backup_db")
    assert hashlib.sha256(dump.read_bytes()).hexdigest() == checksum
    run(
        restore,
        cwd=BACKEND,
        expected_error="restricted to a localhost database",
        APP_ENV="production",
        FIREBASE_AUTH_EMULATOR_HOST="",
        FIREBASE_PROJECT_ID="courtmate-verification",
    )
    run(
        restore,
        cwd=BACKEND,
        expected_error="Refusing to reset or restore the runtime database.",
        TEST_DATABASE_URL=source,
    )
    run(restore, cwd=BACKEND)
    print("Backup exported and restored. Checking rows and rollback.", flush=True)

    restored = build_engine(target)
    with Session(restored) as session:
        assert session.scalar(text("SHOW server_version")) == version
        assert_same_snapshot(baseline, inspect(session))
        counts = verify_catalog(session, ids)
        for key in (
            "published_slots",
            "open_rooms",
            "full_rooms",
            "closed_rooms",
            "maintenance",
            "active_offers",
            "scheduled_offers",
            "expired_offers",
        ):
            assert counts[key] > 0, f"Seeded demo is missing {key}."
        assert not counts["violations"], counts["violations"]
        # A referencing table in the disposable target makes pg_restore fail
        # after cleanup has started. The old rows and constraints must survive.
        session.execute(
            text(
                "CREATE TABLE restore_probe (court_id uuid "
                "CONSTRAINT restore_probe_court REFERENCES courts (id))"
            )
        )
        session.execute(
            text("INSERT INTO restore_probe VALUES (:court)"), {"court": ids[0]}
        )
        session.commit()
        run(restore, **failed)
        assert_same_snapshot(baseline, inspect(session))
        assert session.scalar(text("SELECT court_id FROM restore_probe")) == ids[0]
    restored.dispose()
    day = (playing_date(now) + timedelta(days=1)).isoformat()
    usable(target, ids, owner, player, day)
    pg_tools = {
        tool: run(["docker", "compose", "exec", "-T", "db", tool, "--version"])
        for tool in ("pg_dump", "pg_restore")
    }
    assert all(value.split()[2] == version.split()[0] for value in pg_tools.values())
    return {
        "postgres": version,
        "pg_tools": pg_tools,
        "migration_heads": sorted(required_heads()),
        "demo": counts,
        "tables": baseline["tables"],
        "constraints_matched": len(baseline["constraints"]),
        "same_day_reseed": True,
        "atomic_export_failure": True,
        "transactional_restore_failure": True,
        "restore_guard": True,
        "restored_api_and_room_join": True,
    }


def main() -> None:
    output = Path(sys.argv[1]).resolve()
    settings = get_settings()
    if settings.app_env != "test" or not settings.firebase_project_id.startswith(
        "demo-"
    ):
        raise RuntimeError(
            "Run the backup check with APP_ENV=test and a demo Auth Emulator."
        )
    settings.validate_runtime()
    marker = uuid4().hex
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    password = uuid4().hex
    base = f"postgresql+psycopg://courtmate:{password}@127.0.0.1:{port}"
    os.environ.update(
        COMPOSE_PROJECT_NAME=f"courtmate-backup-{marker}",
        POSTGRES_PORT=str(port),
        POSTGRES_PASSWORD=password,
        DATABASE_URL=f"{base}/courtmate",
        MIGRATION_DATABASE_URL=f"{base}/courtmate",
    )
    subjects: list[str] = []
    compose = ["docker", "compose"]
    try:
        run([*compose, "up", "-d", "--wait", "db"])
        with TemporaryDirectory() as directory:
            proof = round_trip(base, Path(directory) / "court.dump", marker, subjects)
    finally:
        try:
            for uid in subjects:
                auth.delete_user(uid, app=firebase_app())
        finally:
            run([*compose, "down", "--volumes"])
    commit = run(["git", "rev-parse", "HEAD"])
    output.write_text(
        json.dumps(
            {"commit": commit, "run_id": os.getenv("GITHUB_RUN_ID"), **proof}, indent=2
        )
        + "\n"
    )
    print("Backup round trip, rollback on failure and restored API checks passed.")


if __name__ == "__main__":
    main()
