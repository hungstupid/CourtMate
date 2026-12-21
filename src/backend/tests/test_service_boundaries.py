"""PA4 service rules exercised without PostgreSQL, Firebase or wall-clock time."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.db.models import Booking, BookingSlot, Court, Room, Slot, SlotOffer, User
from app.services import bookings, common, courts, offers, rooms

START = datetime(2026, 12, 21, 16, tzinfo=UTC)  # Monday 23:00 in Vietnam
HOUR = timedelta(hours=1)
TICK = timedelta(microseconds=1)


def test_midnight_is_exclusive_for_slots_and_opening_hours():
    windows = [{"weekday": 0, "opens_minute": 1380, "closes_minute": 1440}]
    end = START + HOUR
    assert common.validate_interval(START, end, slot=True) == (START, end)
    assert courts._fits_windows(START, end, windows)
    assert not courts._fits_windows(START, end + HOUR, windows)
    assert not common.overlaps(START, end, end, end + HOUR)
    assert common.overlaps(START, end, end - TICK, end + HOUR)
    with pytest.raises(HTTPException) as error:
        common.validate_interval(START, end + HOUR, slot=True)
    assert error.value.detail["code"] == "slot_date"


@pytest.mark.parametrize("day", [date(1999, 12, 31), date(2100, 1, 1)])
def test_unsupported_playing_day_is_a_client_error(day):
    with pytest.raises(HTTPException) as error:
        common.playing_day_bounds(day)
    assert error.value.status_code == 422
    assert error.value.detail["code"] == "DATE_OUT_OF_RANGE"


@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"base_price_vnd": True}, "INVALID_PRICE"),
        ({"base_price_vnd": 2**63}, "INVALID_PRICE"),
        ({"contact": "a" * 201}, "INVALID_COURT"),
        ({"photo_urls": ["https://example.org/p"] * 21}, "INVALID_PHOTOS"),
        ({"photo_urls": ["https://[invalid"]}, "INVALID_PHOTOS"),
        ({"photo_urls": ["https://example.org/" + "a" * 2048]}, "INVALID_PHOTOS"),
        ({"photo_urls": ["file:///tmp/photo"]}, "INVALID_PHOTOS"),
        ({"owner_id": uuid4()}, "INVALID_FIELDS"),
    ],
)
def test_invalid_listing_never_reaches_persistence(changes, code):
    session = Mock(spec=Session)
    owner = User(id=uuid4(), role="owner")
    data = dict(
        name="Court",
        sport="Tennis",
        address="12 Example",
        area="Demo",
        base_price_vnd=120000,
        max_players=4,
    )
    with pytest.raises(HTTPException) as error:
        courts.create_court(session, owner, data | changes)
    assert error.value.status_code == 422
    assert error.value.detail["code"] == code
    session.add.assert_not_called()
    session.flush.assert_not_called()


def test_missing_slot_does_not_produce_partial_review():
    session = Mock(spec=Session)
    available = Slot(id=uuid4(), court_id=uuid4())
    session.execute.return_value = [available]
    with pytest.raises(HTTPException) as error:
        bookings.review_booking(session, User(role="player"), [available.id, uuid4()])
    assert error.value.status_code == 404
    assert error.value.detail["code"] == "SLOT_NOT_FOUND"
    session.add.assert_not_called()


def test_cancellation_uses_first_instant_and_server_cutoff():
    booking = Booking(status="CONFIRMED", start_at=START)
    cutoff = START - 6 * HOUR
    assert bookings._cancellation(booking, cutoff) == (True, None)
    for instant in (cutoff + TICK, START):
        allowed, reason = bookings._cancellation(booking, instant)
        assert not allowed and reason
    booking.status = "CANCELLED"
    assert not bookings._cancellation(booking, cutoff)[0]


def test_offer_eligibility_rechecks_regular_price_and_slot_state():
    slot = Slot(id=uuid4(), start_at=START, price_vnd=120000)
    offer = SlotOffer(
        id=uuid4(),
        mode="automatic",
        status="SCHEDULED",
        lead_hours=Decimal("1.5"),
        price_vnd=90000,
    )
    threshold = START - timedelta(minutes=90)
    assert not offers.describe(slot, threshold - TICK, offer, lambda: True)["eligible"]
    assert offers.describe(slot, threshold, offer, lambda: True)["eligible"]
    assert not offers.describe(slot, threshold, offer, lambda: False)["eligible"]
    slot.price_vnd = offer.price_vnd
    assert not offers.describe(slot, threshold, offer, lambda: True)["eligible"]
    assert offers.describe(slot, START, offer, lambda: True)["status"] == "EXPIRED"


def test_room_never_estimates_from_a_gap_even_when_totals_match():
    booking = Booking(
        status="CONFIRMED",
        start_at=START - HOUR,
        end_at=START + HOUR,
        total_price_vnd=240001,
    )
    rows = [
        BookingSlot(
            position=0,
            start_at=START - HOUR,
            end_at=START,
            slot_version=1,
            price_vnd=120000,
        ),
        BookingSlot(
            position=1,
            start_at=START,
            end_at=START + HOUR,
            slot_version=1,
            price_vnd=120001,
        ),
    ]
    room = Room(capacity=2)
    summary = rooms._summary(Court(), booking, room, START - 2 * HOUR, 2, rows)
    assert summary["estimated_share_vnd"] == 120001
    assert summary["status"] == "FULL"
    rows[1].start_at += timedelta(minutes=30)
    assert rooms._estimate(booking, 2, rows) is None
    booking.status = "CANCELLED"
    assert rooms._closure_reason(room, booking, START) == "BOOKING_CANCELLED"
