"""Exercise service decisions using in-memory rows and fixed database responses."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.db.models import Booking, BookingSlot, Court, Room, Slot, SlotOffer, User
from app.services import bookings, common, offers, rooms

START = datetime(2026, 12, 21, 13, tzinfo=UTC)  # 20:00 local
HOUR = timedelta(hours=1)
TICK = timedelta(microseconds=1)


@pytest.fixture
def court():
    return Court(id=uuid4(), active=True, version=1, owner_id=uuid4())


@pytest.fixture
def player():
    return User(id=uuid4(), role="player")


def published(court, start, hours=1):
    return Slot(
        id=uuid4(),
        court_id=court.id,
        start_at=start,
        end_at=start + hours * HOUR,
        price_vnd=100001,
        version=1,
        published=True,
    )


@pytest.mark.parametrize(
    ("start", "end", "code"),
    [
        (START.replace(tzinfo=None), START + HOUR, "timezone_required"),
        (START, START, "invalid_interval"),
        (START, START + HOUR / 2, "slot_duration"),
        (START - HOUR, START + 4 * HOUR, "slot_duration"),
        (START, START + HOUR + TICK, "slot_grid"),
        (START, datetime(2100, 1, 1, tzinfo=UTC), "DATE_OUT_OF_RANGE"),
    ],
)
def test_invalid_slot_window(start, end, code):
    with pytest.raises(HTTPException) as error:
        common.validate_interval(start, end, slot=True)
    assert error.value.status_code == 422
    assert error.value.detail["code"] == code


@pytest.mark.parametrize("hours", [1, 4])
def test_review_orders_slots_and_totals_at_duration_limits(court, player, hours):
    slots = [published(court, START + i * HOUR) for i in range(hours)]
    db = Mock(spec=Session)
    db.execute.return_value = slots
    db.scalars.return_value = slots[::-1]
    # Court lock, availability per slot, no conflict, no discounts.
    db.scalar.side_effect = [court, *(["AVAILABLE"] * hours), None, *([None] * hours)]
    result = bookings.review_booking(
        db, player, [s.id for s in reversed(slots)], lambda _: START - HOUR
    )
    assert result["slot_ids"] == [s.id for s in slots]
    assert result["total_price_vnd"] == hours * 100001
    assert result["duration_minutes"] == hours * 60
    assert result["end_at"] == START + hours * HOUR
    db.add.assert_not_called()


@pytest.mark.parametrize(("offset", "length"), [(1.5, 1), (0.5, 1), (4, 1)])
def test_gap_overlap_or_next_local_day_invalidates_whole_selection(
    court, offset, length
):
    slots = [published(court, START), published(court, START + offset * HOUR, length)]
    db = Mock(spec=Session)
    db.scalars.return_value = slots
    db.scalar.return_value = "AVAILABLE"
    with pytest.raises(HTTPException) as error:
        bookings._locked_selection(
            db, court, [s.id for s in slots], lambda _: START - HOUR
        )
    assert error.value.detail["code"] == "INVALID_SELECTION"
    db.add.assert_not_called()


def test_adjacent_valid_slots_can_exceed_combined_limit(court):
    slots = [published(court, START - HOUR, 3), published(court, START + 2 * HOUR, 2)]
    db = Mock(spec=Session)
    db.scalars.return_value = slots
    db.scalar.return_value = "AVAILABLE"
    with pytest.raises(HTTPException) as error:
        bookings._locked_selection(
            db, court, [s.id for s in slots], lambda _: START - 2 * HOUR
        )
    assert error.value.detail["code"] == "INVALID_SELECTION"


def test_changed_quote_returns_corrected_review_without_claiming(court, player):
    slot = published(court, START)
    db = Mock(spec=Session)
    db.scalar.return_value = None
    now = START - HOUR
    old = bookings._review(db, player, court, [slot], now)
    slot.price_vnd += 1
    db.execute.return_value = [slot]
    db.scalars.return_value = [slot]
    db.scalar.side_effect = [court, None, "AVAILABLE", None, None]
    with pytest.raises(HTTPException) as error:
        bookings.confirm_booking(db, player, [slot.id], old["quote"], lambda _: now)
    assert error.value.detail["code"] == "QUOTE_CHANGED"
    corrected = error.value.detail["review"]
    assert corrected["total_price_vnd"] == slot.price_vnd
    assert corrected["quote"] != old["quote"]
    assert corrected["confirmation_id"] != str(old["confirmation_id"])
    db.add.assert_not_called()
    db.add_all.assert_not_called()
    assert court.version == slot.version == 1


def test_receipt_on_six_hour_cutoff_survives_lock_wait(court, player):
    booking = Booking(
        id=uuid4(),
        player_id=player.id,
        court_id=court.id,
        start_at=START,
        status="CONFIRMED",
    )
    room = Room(id=uuid4())
    slot = published(court, START)
    db = Mock(spec=Session)
    db.scalar.side_effect = [court.id, court, booking, room, None, room.id]
    locked_slots = Mock()
    locked_slots.all.return_value = [slot]
    db.scalars.side_effect = [locked_slots, [BookingSlot(slot_id=slot.id)]]
    db.get.return_value = court
    cutoff = START - 6 * HOUR
    receipt = bookings.cancel_booking(
        db, player, booking.id, lambda _: cutoff + TICK, receipt_at=cutoff
    )
    assert receipt["status"] == "CANCELLED"
    assert receipt["cancelled_at"] == cutoff + TICK
    assert not receipt["can_cancel"] and not receipt["can_create_room"]
    assert room.closed_reason == "BOOKING_CANCELLED"
    assert slot.version == court.version == 2


@pytest.mark.parametrize(
    ("other_player", "code"),
    [(True, "NOT_BOOKING_OWNER"), (False, "CANCELLATION_TOO_LATE")],
)
def test_rejected_cancellation_preserves_room_and_booking(
    court, player, other_player, code
):
    booking = Booking(
        id=uuid4(),
        player_id=uuid4() if other_player else player.id,
        start_at=START,
        status="CONFIRMED",
    )
    room = Room()
    db = Mock(spec=Session)
    db.scalar.side_effect = [court.id, court, booking, room]
    with pytest.raises(HTTPException) as error:
        bookings.cancel_booking(
            db, player, booking.id, lambda _: START - 6 * HOUR + TICK
        )
    assert error.value.detail["code"] == code
    assert booking.status == "CONFIRMED" and room.closed_reason is None
    db.execute.assert_not_called()


@pytest.mark.parametrize(
    ("before", "action", "target"),
    [
        (HOUR + TICK, "cancel", "CANCELLED"),
        (HOUR, "deactivate", "DEACTIVATED"),
        (HOUR, "cancel", None),
    ],
)
def test_offer_action_rechecks_state_after_lock(court, before, action, target):
    owner = User(id=court.owner_id, role="owner")
    slot = published(court, START)
    offer = SlotOffer(
        id=uuid4(),
        slot_id=slot.id,
        status="SCHEDULED",
        mode="automatic",
        lead_hours=Decimal(1),
        price_vnd=50000,
    )
    db = Mock(spec=Session)
    db.scalar.side_effect = [slot.id, court.id, court, "AVAILABLE"]
    db.get.side_effect = [slot, offer]

    def finish():
        return offers.finish_offer(
            db, owner, offer.id, action, lambda _: START - before
        )

    if target is None:
        with pytest.raises(HTTPException) as error:
            finish()
        assert error.value.detail["code"] == "OFFER_STATE_CHANGED"
        assert error.value.detail["offer"]["status"] == "ACTIVE"
        assert court.version == 1
        db.flush.assert_not_called()
    else:
        result = finish()
        assert result["status"] == offer.status == target
        assert not result["eligible"]
        assert court.version == 2


def test_foreign_owner_cannot_edit_offer(court):
    db = Mock(spec=Session)
    db.scalar.side_effect = [court.id, court]
    with pytest.raises(HTTPException) as error:
        offers.create_offer(
            db, User(id=uuid4(), role="owner"), uuid4(), "manual", 100, Decimal(24)
        )
    assert error.value.status_code == 403
    assert error.value.detail["code"] == "court_forbidden"
    db.add.assert_not_called()


@pytest.mark.parametrize(
    ("now", "count", "duplicate", "code"),
    [
        (START - TICK, 2, False, "ROOM_FULL"),
        (START - TICK, 2, True, "ALREADY_MEMBER"),
        (START, 1, False, "ROOM_CLOSED"),
    ],
)
def test_join_checks_closure_and_duplicate_before_capacity(
    court, player, now, count, duplicate, code
):
    db = Mock(spec=Session)
    booking = Booking(id=uuid4(), start_at=START, status="CONFIRMED")
    room = Room(id=uuid4(), capacity=2)
    db.scalar.side_effect = [booking.id, court.id, court, booking, room, count]
    db.get.return_value = object() if duplicate else None
    with pytest.raises(HTTPException) as error:
        rooms.join_room(db, player, room.id, lambda _: now)
    assert error.value.detail["code"] == code
    assert room.closed_reason == ("PLAY_STARTED" if now == START else None)
    db.add.assert_not_called()


@pytest.mark.parametrize("missing", ["booking", "room"])
def test_rows_disappearing_during_lock_are_reported(court, player, missing):
    db = Mock(spec=Session)
    booking = Booking(id=uuid4())
    db.scalar.side_effect = [
        booking.id,
        court.id,
        court,
        None if missing == "booking" else booking,
        None,
    ]
    with pytest.raises(HTTPException) as error:
        rooms.join_room(db, player, uuid4())
    assert error.value.status_code == 404
    assert error.value.detail["code"] == f"{missing.upper()}_NOT_FOUND"
    db.add.assert_not_called()


def test_invalid_cost_snapshot_never_displays_a_share(court):
    booking = Booking(
        status="CONFIRMED", start_at=START, end_at=START + HOUR, total_price_vnd=120001
    )
    row = BookingSlot(
        position=0,
        slot_version=1,
        start_at=START,
        end_at=START + HOUR,
        price_vnd=120000,
    )
    result = rooms._summary(court, booking, Room(capacity=4), START - HOUR, 3, [row])
    assert result["estimated_share_vnd"] is None
    assert result["estimate_status"] == "unavailable"
    assert result["remaining_places"] == 1
    row.price_vnd = 120001
    assert rooms._estimate(booking, 3, [row]) == 40000
