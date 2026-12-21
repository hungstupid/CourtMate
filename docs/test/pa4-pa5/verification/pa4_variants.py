"""Supplementary runs against the verified service revision, outside the CI count.

See README.md in this directory for the isolated PostgreSQL command."""

import pytest
import test_bookings as reservations
import test_concurrency as races
import test_offers as discounts
import test_room_concurrency as play
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.db.models import Booking, BookingSlot, RoomMember, Slot, SlotClaim
from app.services import rooms

booking_data = reservations.booking_data


@pytest.fixture
def equal_prices(race_data):
    with Session(race_data["engine"]) as session, session.begin():
        session.execute(
            update(Slot)
            .where(Slot.court_id == race_data["court"])
            .values(price_vnd=120000)
        )
    return race_data


race_data = races.race_data


def test_tc025(booking_data):
    reservations.test_quote_change_rejects_every_slot_and_returns_fresh_review(
        booking_data, (100000, 150000)
    )


def test_tc026(equal_prices):
    d = equal_prices
    ids = d["slots"]
    choices = [ids[:2]] * 5 + [ids[1:3]] * 5
    ops = [
        races.confirm_operation(d, p, s, races.quote_for(d, p, s))
        for p, s in zip(d["players"], choices, strict=True)
    ]
    results = races.contended(d, ops)
    assert sum(x["ok"] for x in results) == 1
    assert all(x["ok"] or x["status"] == 409 for x in results)
    with Session(d["engine"]) as db:
        b = db.scalars(select(Booking).where(Booking.court_id == d["court"])).one()
        assert b.total_price_vnd == 240000
        selected = choices[d["players"].index(b.player_id)]
        for model in (BookingSlot, SlotClaim):
            assert set(
                db.scalars(select(model.slot_id).where(model.booking_id == b.id))
            ) == set(selected)
        other = next(iter(set(ids[:3]) - set(selected)))
        assert races.quote_for(d, d["players"][0], [other])


def test_tc048(equal_prices):
    d = equal_prices
    rid = play.created_room(d, play.confirmed_booking(d), capacity=4)
    users = d["players"]
    with Session(d["engine"]) as db, db.begin():
        for player in users[1:3]:
            play.join_operation(d, rid, player)(db)
    results = races.contended(
        d, [play.join_operation(d, rid, p) for p in users[3:6] + [users[3]]]
    )
    assert sum(x["ok"] for x in results) == 1
    assert all(x["ok"] or x["status"] == 409 for x in results)
    with Session(d["engine"]) as db:
        state = rooms.room_detail(db, rid, clock=races.fixed_clock)
        assert state["status"] == "FULL" and state["estimated_share_vnd"] == 60000
        members = set(
            db.scalars(select(RoomMember.player_id).where(RoomMember.room_id == rid))
        )
        assert len(members) == 4 and set(users[:3]) < members


def test_tc061(equal_prices):
    discounts.test_eight_hour_combined_cancel_rechecks_offer_window_and_terminal_state(
        equal_prices, "automatic", 24, None, True
    )
