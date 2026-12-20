"""Rebuild just the authenticated hosted demo fixtures from a tested backup."""

import argparse
import json
import os
import secrets
import subprocess
import time
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import certifi
import firebase_admin
from firebase_admin import auth, credentials
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.db.readiness import check_schema
from app.db.session import build_engine
from app.scripts import demo_cloud as cloud
from app.scripts import demo_seed as seed
from app.scripts.demo_verify import verify_catalog

PRIVATE = Path("../../.secrets")
CATALOG = seed.read_catalog()
IDS = [seed.fixture_id(row["key"]) for row in CATALOG]
INDEXES = (0, 1, 2, 48, 49, 50, 56, 57, 24, 25)
SMALL = [IDS[i] for i in INDEXES]
SCOPE = {k: v for k, v in cloud.TABLES.items() if k != "users"}


@contextmanager
def restored(url):
    u = make_url(url)
    password = secrets.token_urlsafe(24)
    container = subprocess.check_output(
        [
            "docker",
            "run",
            "--rm",
            "-d",
            "-p",
            "127.0.0.1::5432",
            "-e",
            "POSTGRES_PASSWORD",
            "postgres:17-alpine",
        ],
        env={**os.environ, "POSTGRES_PASSWORD": password},
        text=True,
    ).strip()

    def docker(*args, **kwargs):
        return subprocess.run(
            ["docker", "exec", "-i", container, *args], check=True, **kwargs
        )

    try:
        for _ in range(60):
            try:
                docker(
                    "pg_isready",
                    "-h",
                    "127.0.0.1",
                    "-U",
                    "postgres",
                    stdout=subprocess.DEVNULL,
                )
                break
            except subprocess.CalledProcessError:
                time.sleep(1)
        port = (
            subprocess.check_output(
                ["docker", "port", container, "5432/tcp"], text=True
            )
            .strip()
            .split(":")[-1]
        )
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S")
        archive = PRIVATE / f"demo-{stamp}.dump"
        docker("sh", "-c", "cat >/tmp/ca.pem", input=Path(certifi.where()).read_bytes())
        with archive.open("xb") as out:
            docker(
                "sh",
                "-c",
                'read -r PGPASSWORD && export PGPASSWORD && exec pg_dump -Fc -d "$1"',
                "dump",
                f"host={cloud.HOST} dbname={cloud.DATABASE} user={u.username} "
                f"sslmode=verify-full sslrootcert=/tmp/ca.pem",
                input=(u.password + "\n").encode(),
                stdout=out,
            )
        with archive.open("rb") as src:
            docker(
                "pg_restore",
                "--no-owner",
                "--no-acl",
                "--exit-on-error",
                "-U",
                "postgres",
                "-d",
                "postgres",
                stdin=src,
            )
        print("Restored", archive)
        engine = build_engine(
            f"postgresql://postgres:{password}@127.0.0.1:{port}/postgres"
        )
        with Session(engine) as s, s.begin():
            check_schema(s.connection())
            yield s
    finally:
        subprocess.run(
            ["docker", "stop", container], check=True, stdout=subprocess.DEVNULL
        )


def inspect(s):
    expected = {
        seed.fixture_id(key): seed.PREFIX + key
        for role, n in (("owner", seed.OWNER_COUNT), ("player", seed.PLAYER_COUNT))
        for i in range(1, n + 1)
        for key in [f"{role}-{i:02}"]
    }
    cloud.validate_existing(s, {"courts": []}, expected)
    if (
        dict(
            s.execute(
                text("SELECT id,firebase_uid FROM users WHERE id=ANY(:actors)"),
                {"actors": list(expected)},
            ).all()
        )
        != expected
    ):
        raise RuntimeError("Missing demo identities")
    owners = dict(
        s.execute(
            text("SELECT id,owner_id FROM courts WHERE id=ANY(:ids)"), {"ids": IDS}
        ).all()
    )
    for order, count in [(range(len(IDS)), seed.OWNER_COUNT), (INDEXES, 2)]:
        if owners == {
            IDS[i]: seed.fixture_id(f"owner-{n % count + 1:02}")
            for n, i in enumerate(order)
        }:
            break
    else:
        raise RuntimeError("Unexpected catalogue or ownership")
    for table, col in (
        ("bookings", "player_id"),
        ("room_members", "player_id"),
        ("rooms", "organizer_id"),
    ):
        if s.scalar(
            text(
                f"SELECT EXISTS(SELECT FROM {table} WHERE {SCOPE[table]} "
                f"AND NOT ({col}=ANY(:actors)))"
            ),
            {"ids": IDS, "actors": list(expected)},
        ):
            raise RuntimeError("Non-fixture participant. Preserve data and review.")
    return {
        t: s.execute(
            text(
                f"SELECT count(*),md5(string_agg(to_jsonb(r)::text,',' "
                f"ORDER BY to_jsonb(r)::text)) FROM {t} r WHERE {where}"
            ),
            {"ids": IDS},
        ).one()
        for t, where in SCOPE.items()
    }


def clear(s):
    for name, where in reversed(SCOPE.items()):
        s.execute(text(f"DELETE FROM {name} WHERE {where}"), {"ids": IDS})


def populate(s):
    now = seed.database_now(s).astimezone(seed.LOCAL_TZ)
    owners = seed.users(s, "owner", 2)
    players = seed.users(s, "player", 6)
    for n, i in enumerate(INDEXES):
        owner = owners[n % 2]
        court = seed.venue(s, CATALOG[i], owner, cloud.ORIGIN)
        court.base_price_vnd = (320, 300, 350, 90, 110, 95, 180, 220, 130, 140)[
            n
        ] * 1000
        s.flush()
        hours = (7, 8, 11, 15, 17, 18, 19, 20)
        near = (now + timedelta(hours=2)).replace(minute=0, second=0, microsecond=0)
        if n == 9:
            seed.courts.replace_hours(
                s,
                owner,
                court.id,
                [
                    {"weekday": d, "opens_minute": 0, "closes_minute": 1440}
                    for d in range(7)
                ],
            )
        days = []
        for offset in range(8):
            day = now.date() + timedelta(days=offset)
            times = set(hours)
            if n == 9 and day == near.date():
                times.add(near.hour)
            days.append(
                seed.publish(
                    s,
                    court,
                    owner,
                    day,
                    tuple(sorted(h for h in times if offset or h > now.hour)),
                )
            )

        def book(player, slots, clock=now, court=court):
            result = seed.make_booking(s, court, players[player], slots, clock)
            if not result:
                raise RuntimeError("Missing booking")
            return result

        if n < 2:
            slot = seed.publish(
                s, court, owner, now.date() - timedelta(days=2 + n), (17,)
            )[17]
            book(0, [slot], slot.start_at - timedelta(days=1))
            block = days[1][11]
            seed.courts.add_maintenance(
                s,
                owner,
                court.id,
                {"start_at": block.start_at, "end_at": block.end_at},
                clock=seed.fixed_clock(now),
            )
        if n < 5:
            slot = days[2 + n % 3][15]
            booking = book(n, [slot])
            clock = seed.fixed_clock(now)
            room = seed.rooms.create_room(
                s, players[n], booking["id"], [6, 4, 4, 5, 6][n], clock
            )
            for p in [[1], [3, 4], [3, 4, 5], [], [0]][n]:
                seed.rooms.join_room(s, players[p], room["id"], clock)
            if n == 3:
                seed.rooms.close_room(s, players[n], room["id"], clock)
        if n < 4:
            automatic = n == 3
            slot = (
                days[3][17]
                if automatic
                else next(
                    x
                    for d in days
                    for x in d.values()
                    if now < x.start_at <= now + timedelta(hours=24)
                    and x.start_at.astimezone(seed.LOCAL_TZ).hour != 11
                )
            )
            seed.offers.create_offer(
                s,
                owner,
                slot.id,
                "automatic" if automatic else "manual",
                slot.price_vnd * 3 // 4,
                Decimal(12),
                seed.fixed_clock(now),
            )
            if n == 2:
                book(5, [slot])
                seed.offers.current(s, court, slot, now)
        if n < 6:
            book(n, [days[1][18], days[1][19]])
        if n == 9:
            book(0, [days[(near.date() - now.date()).days][near.hour]])
            cancelled = book(0, [days[5][8]])
            seed.bookings.cancel_booking(
                s, players[0], cancelled["id"], seed.fixed_clock(now)
            )
    s.flush()


def verify(s):
    report = verify_catalog(s, SMALL)
    print(report)
    if (
        report["violations"]
        or report["courts"] != 10
        or report["future_slots"] < 400
        or report["bookings"] != 16
        or report["rooms"] != 5
    ):
        raise RuntimeError("Demo check failed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    url = json.loads(Path(".secrets/neon-demo-direct.json").read_text())["url"]
    cloud.validate_target(url)
    print(cloud.TARGET)
    engine = build_engine(url)
    with Session(engine) as s, s.begin():
        s.execute(text("SET TRANSACTION READ ONLY"))
        check_schema(s.connection())
        print({t: s.scalar(text(f"SELECT count(*) FROM {t}")) for t in cloud.TABLES})
        if args.verify:
            inspect(s)
            verify(s)
            return
    with restored(url) as local:
        baseline = inspect(local)
        print("Replace", {t: r[0] for t, r in baseline.items()})
        clear(local)
        populate(local)
        verify(local)
        rows = {
            name: local.scalar(
                text(f"SELECT jsonb_agg(to_jsonb(r)) FROM {name} r WHERE {where}"),
                {"ids": SMALL},
            )
            for name, where in SCOPE.items()
        }
        if not args.apply:
            print("Dry run. No hosted data changed.")
            return
        identities()
        with Session(engine) as s, s.begin():
            s.execute(text("SET LOCAL lock_timeout='3s'"))
            s.execute(
                text(
                    "LOCK TABLE "
                    + ",".join(cloud.TABLES)
                    + " IN SHARE ROW EXCLUSIVE MODE"
                )
            )
            check_schema(s.connection())
            if inspect(s) != baseline:
                raise RuntimeError("Catalogue changed since backup")
            clear(s)
            for name, data in rows.items():
                s.execute(
                    text(
                        f"INSERT INTO {name} SELECT * FROM jsonb_populate_recordset("
                        f"NULL::{name},CAST(:rows AS jsonb))"
                    ),
                    {"rows": json.dumps(data)},
                )
            s.execute(
                text(
                    "UPDATE users SET registration_email=:email "
                    "WHERE id=:id AND registration_email IS NULL"
                ),
                {
                    "email": cloud.cloud_email("owner-02"),
                    "id": seed.fixture_id("owner-02"),
                },
            )
            verify(s)


def identities():
    app = firebase_admin.initialize_app(
        credentials.Certificate(".secrets/service-account.json")
    )
    if app.project_id != cloud.PROJECT:
        raise RuntimeError("Unexpected Firebase project")
    for key in (*seed.DEMO_LOGINS, "owner-02"):
        try:
            account = auth.get_user(seed.PREFIX + key, app=app)
        except auth.UserNotFoundError:
            if key != "owner-02":
                raise
            path = PRIVATE / "owner-02.json"
            if not path.exists():
                with path.open("x") as f:
                    json.dump({"owner-02": secrets.token_urlsafe(24)}, f)
            account = auth.create_user(
                uid=seed.PREFIX + key,
                email=cloud.cloud_email(key),
                password=json.loads(path.read_text())[key],
                app=app,
            )
        if account.email != cloud.cloud_email(key) or account.disabled:
            raise RuntimeError("Unexpected demo identity")


if __name__ == "__main__":
    main()
