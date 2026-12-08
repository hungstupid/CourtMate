"""Check the committed workload's rows before the marker-scoped cleanup."""

import json
import os
import platform
import re
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.orm import Session

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src/backend"))
from app.db.models import Booking, BookingSlot, Court, Slot, SlotClaim, User  # noqa: E402
from app.db.session import build_engine  # noqa: E402
from app.scripts.reset_test import ensure_test_database  # noqa: E402


def verify(session: Session, fixture: dict) -> dict:
    marker = fixture["marker"]
    if not re.fullmatch(r"e2e-[a-f0-9]{32}", marker):
        raise ValueError("Expected a generated benchmark marker.")
    court_id = UUID(fixture["court"])
    users = session.scalars(
        select(User).where(
            User.registration_email.startswith(marker + "-", autoescape=True)
        )
    ).all()
    players = {user.id for user in users if user.role == "player"}
    owners = {user.id for user in users if user.role == "owner"}
    assert len(players) == 30 and len(owners) == 1
    courts = session.scalars(select(Court).where(Court.owner_id.in_(owners))).all()
    assert len(courts) == 1 and courts[0].id == court_id
    slots = session.scalars(
        select(Slot).where(Slot.court_id == court_id).order_by(Slot.start_at)
    ).all()
    assert [str(slot.id) for slot in slots] == fixture["slots"] and len(slots) == 8
    assert all(slot.published and slot.price_vnd == 120000 for slot in slots)
    slots_by_id = {slot.id: slot for slot in slots}
    bookings = session.scalars(
        select(Booking).where(Booking.court_id == court_id).order_by(Booking.start_at)
    ).all()
    booking_ids = [booking.id for booking in bookings]
    states = Counter(booking.status for booking in bookings)
    assert states["CANCELLED"] > 0
    snapshots = defaultdict(list)
    for snapshot in session.scalars(
        select(BookingSlot)
        .where(BookingSlot.booking_id.in_(booking_ids))
        .order_by(BookingSlot.position)
    ):
        snapshots[snapshot.booking_id].append(snapshot)
    claims = defaultdict(set)
    for claim in session.scalars(
        select(SlotClaim).where(SlotClaim.slot_id.in_(slots_by_id))
    ):
        claims[claim.booking_id].add(claim.slot_id)
    assert claims.keys() <= set(booking_ids)
    prior_end = None
    for booking in bookings:
        assert booking.player_id in players and booking.total_price_vnd == 240000
        pair = snapshots[booking.id]
        assert len(pair) == 2 and pair[0].end_at == pair[1].start_at
        assert (pair[0].start_at, pair[1].end_at) == (booking.start_at, booking.end_at)
        for row in pair:
            slot = slots_by_id[row.slot_id]
            assert (row.start_at, row.end_at, row.price_vnd) == (
                slot.start_at,
                slot.end_at,
                slot.price_vnd,
            )
        if booking.status == "CONFIRMED":
            assert prior_end is None or prior_end <= booking.start_at
            prior_end = booking.end_at
            assert claims[booking.id] == {row.slot_id for row in pair}
        else:
            assert booking.status == "CANCELLED" and not claims[booking.id]

    return {
        "courts": len(courts),
        "slots": len(slots),
        "players": len(players),
        "owners": len(owners),
        "booking_status_counts": dict(states),
        "overlapping_confirmed_intervals": 0,
        "complete_snapshots_and_claims": True,
        "postgres": session.scalar(text("SHOW server_version")),
    }


def main() -> None:
    fixture = json.loads(Path(sys.argv[1]).read_text())
    output = Path(sys.argv[2])
    engine = build_engine(ensure_test_database())
    with Session(engine) as session:
        result = verify(session, fixture)
    engine.dispose()
    evidence = {
        "commit": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], text=True
        ).strip(),
        "run_id": os.getenv("GITHUB_RUN_ID"),
        "platform": platform.platform(),
        "workload": {"vus": 30, "warmup_s": 5, "steady_s": 60, "think_s": 1},
        **result,
    }
    output.write_text(json.dumps(evidence, indent=2) + "\n")
    bookings = sum(result["booking_status_counts"].values())
    print(f"Verified benchmark snapshots and claims for {bookings} bookings.")


if __name__ == "__main__":
    main()
