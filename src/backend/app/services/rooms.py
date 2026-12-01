"""Open Play membership serialized by the source court's PostgreSQL row lock."""

from collections import defaultdict
from datetime import datetime
from itertools import groupby
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.db.models import Booking, BookingSlot, Court, Room, RoomMember, User
from app.services.common import Clock, database_now, fail, lock_court


def _player(user: User) -> None:
    if user.role != "player":
        fail(
            "PLAYER_REQUIRED", "Only a Player may create or participate in a room.", 403
        )


def _locked_booking(session: Session, booking_id: UUID) -> tuple[Court, Booking]:
    court_id = session.scalar(select(Booking.court_id).where(Booking.id == booking_id))
    if court_id is None:
        fail("BOOKING_NOT_FOUND", "Booking not found.", 404)
    court = lock_court(session, court_id)
    booking = session.scalar(
        select(Booking)
        .where(Booking.id == booking_id, Booking.court_id == court.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if booking is None:
        fail("BOOKING_NOT_FOUND", "Booking not found.", 404)
    return court, booking


def _locked_room(session: Session, room_id: UUID) -> tuple[Court, Booking, Room]:
    booking_id = session.scalar(select(Room.booking_id).where(Room.id == room_id))
    if booking_id is None:
        fail("ROOM_NOT_FOUND", "Room not found.", 404)
    court, booking = _locked_booking(session, booking_id)
    room = session.scalar(
        select(Room)
        .where(Room.id == room_id, Room.booking_id == booking.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if room is None:
        fail("ROOM_NOT_FOUND", "Room not found.", 404)
    return court, booking, room


def _member_count(session: Session, room: Room) -> int:
    return session.scalar(
        select(func.count())
        .select_from(RoomMember)
        .where(RoomMember.room_id == room.id)
    )


class JoinDetectedClosure(HTTPException):
    def __init__(self) -> None:
        super().__init__(
            409,
            {
                "code": "ROOM_CLOSED",
                "message": "The room is closed to membership changes.",
            },
        )


def _closure_reason(room: Room, booking: Booking, now: datetime) -> str | None:
    if room.closed_reason is not None:
        return room.closed_reason
    if booking.status == "CANCELLED":
        return "BOOKING_CANCELLED"
    if now >= booking.start_at:
        return "PLAY_STARTED"
    return None


def _estimate(booking: Booking, count: int, snapshots: list[BookingSlot]) -> int | None:
    total = booking.total_price_vnd
    valid = (
        type(total) is int
        and total > 0
        and count > 0
        and 1 <= len(snapshots) <= 4
        and [row.position for row in snapshots] == list(range(len(snapshots)))
        and all(type(row.price_vnd) is int and row.price_vnd > 0 for row in snapshots)
        and all(row.start_at < row.end_at and row.slot_version > 0 for row in snapshots)
        and sum(row.price_vnd for row in snapshots) == total
    )
    if not valid:
        return None
    if (
        snapshots[0].start_at != booking.start_at
        or snapshots[-1].end_at != booking.end_at
        or any(
            left.end_at != right.start_at
            for left, right in zip(snapshots, snapshots[1:], strict=False)
        )
    ):
        return None
    # Integer round-half-up avoids float money and the platform's tie-to-even round().
    return (2 * total + count) // (2 * count)


def _summary(
    court: Court,
    booking: Booking,
    room: Room,
    now: datetime,
    count: int,
    snapshots: list[BookingSlot],
) -> dict:
    reason = _closure_reason(room, booking, now)
    status = "CLOSED" if reason else "FULL" if count >= room.capacity else "OPEN"
    estimate = _estimate(booking, count, snapshots)
    return {
        "id": room.id,
        "court_id": court.id,
        "court_name": court.name,
        "sport": court.sport,
        "address": court.address,
        "area": court.area,
        "start_at": booking.start_at,
        "end_at": booking.end_at,
        "capacity": room.capacity,
        "member_count": count,
        "remaining_places": max(0, room.capacity - count),
        "status": status,
        "closed_reason": reason,
        "estimated_share_vnd": estimate,
        "estimate_status": "available" if estimate is not None else "unavailable",
        "created_at": room.created_at,
    }


def _roster_query():
    return (
        select(RoomMember.room_id, RoomMember.player_id, User.display_name)
        .join(User, User.id == RoomMember.player_id)
        .order_by(RoomMember.room_id, RoomMember.joined_at, User.id)
    )


def _member(
    room: Room, player_id: UUID, display_name: str, viewer_id: UUID | None = None
) -> dict:
    result = {
        "display_name": display_name or None,
        "is_organizer": player_id == room.organizer_id,
    }
    if viewer_id is not None:
        result["is_self"] = player_id == viewer_id
    return result


def _serialize(
    session: Session,
    court: Court,
    booking: Booking,
    room: Room,
    now: datetime,
    viewer_id: UUID | None = None,
) -> dict:
    members = [
        _member(room, player_id, name, viewer_id)
        for _, player_id, name in session.execute(
            _roster_query().where(RoomMember.room_id == room.id)
        )
    ]
    snapshots = list(
        session.scalars(
            select(BookingSlot)
            .where(BookingSlot.booking_id == booking.id)
            .order_by(BookingSlot.position)
        )
    )
    result = _summary(court, booking, room, now, len(members), snapshots)
    room.closed_reason = result["closed_reason"]
    session.flush()
    return {
        **result,
        "booking_id": booking.id,
        "organizer_id": room.organizer_id,
        "members": members,
    }


def create_room(
    session: Session,
    player: User,
    booking_id: UUID,
    capacity: int,
    clock: Clock = database_now,
) -> dict:
    _player(player)
    if type(capacity) is not int or not 2 <= capacity <= 60:
        fail("INVALID_CAPACITY", "Room capacity must be an integer from 2 to 60.", 422)
    court, booking = _locked_booking(session, booking_id)
    if booking.player_id != player.id:
        fail("NOT_BOOKING_OWNER", "Only the booking's Player may create its room.", 403)
    existing = session.scalar(
        select(Room)
        .where(Room.booking_id == booking.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    now = clock(session)
    if existing is not None:
        fail("ROOM_ALREADY_EXISTS", "This booking already has its linked room.")
    if booking.status != "CONFIRMED" or booking.start_at <= now:
        fail("BOOKING_NOT_ELIGIBLE", "A room requires a future confirmed booking.")
    if capacity > 2 * court.max_players:
        fail("INVALID_CAPACITY", "Room capacity exceeds twice the court capacity.", 422)
    room = Room(
        booking_id=booking.id,
        organizer_id=player.id,
        capacity=capacity,
        created_at=now,
    )
    session.add(room)
    session.flush()
    session.add(RoomMember(room_id=room.id, player_id=player.id, joined_at=now))
    session.flush()
    return _serialize(session, court, booking, room, now)


def room_detail(session: Session, room_id: UUID, clock: Clock = database_now) -> dict:
    court, booking, room = _locked_room(session, room_id)
    result = _serialize(session, court, booking, room, clock(session))
    result.pop("organizer_id")
    result.pop("booking_id")
    return result


def list_rooms(
    session: Session,
    clock: Clock = database_now,
    location: str = "",
    *,
    summary: bool = False,
) -> list[dict]:
    scope = (
        select(Room, Booking, Court)
        .join(Booking, Booking.id == Room.booking_id)
        .join(Court, Court.id == Booking.court_id)
    )
    if location := location.strip():
        scope = scope.where(
            or_(
                Court.address.icontains(location, autoescape=True),
                Court.area.icontains(location, autoescape=True),
            )
        )
    now = clock(session)
    member_count = (
        select(func.count())
        .where(RoomMember.room_id == Room.id)
        .correlate(Room)
        .scalar_subquery()
    )
    rows = session.execute(
        scope.add_columns(BookingSlot, member_count)
        .outerjoin(BookingSlot, BookingSlot.booking_id == Booking.id)
        .order_by(Booking.court_id, Booking.id, Room.id, BookingSlot.position)
    )
    rosters = defaultdict(list)
    if not summary:
        for room_id, player_id, name in session.execute(
            _roster_query().where(
                RoomMember.room_id.in_(scope.with_only_columns(Room.id))
            )
        ):
            rosters[room_id].append((player_id, name))
    results = []
    for room_id, group in groupby(rows, key=lambda row: row[0].id):
        entries = list(group)
        room, booking, court, _, count = entries[0]
        snapshots = [row[3] for row in entries if row[3] is not None]
        roster = rosters[room_id]
        result = _summary(
            court, booking, room, now, count if summary else len(roster), snapshots
        )
        if not summary:
            result["members"] = [
                _member(room, player_id, name) for player_id, name in roster
            ]
        results.append(result)
    return results


def join_room(
    session: Session, player: User, room_id: UUID, clock: Clock = database_now
) -> dict:
    _player(player)
    court, booking, room = _locked_room(session, room_id)
    now = clock(session)
    count = _member_count(session, room)
    reason = _closure_reason(room, booking, now)
    if reason is not None:
        if room.closed_reason is None:
            room.closed_reason = reason
            raise JoinDetectedClosure()
        fail("ROOM_CLOSED", "The room is closed to membership changes.")
    if (
        session.get(RoomMember, (room.id, player.id), populate_existing=True)
        is not None
    ):
        fail("ALREADY_MEMBER", "This Player is already a member of the room.")
    if count >= room.capacity:
        fail("ROOM_FULL", "The room has no remaining place.")
    session.add(RoomMember(room_id=room.id, player_id=player.id, joined_at=now))
    session.flush()
    return _serialize(session, court, booking, room, now)


def leave_room(
    session: Session, player: User, room_id: UUID, clock: Clock = database_now
) -> dict:
    _player(player)
    court, booking, room = _locked_room(session, room_id)
    now = clock(session)
    if _closure_reason(room, booking, now) is not None:
        fail("ROOM_CLOSED", "The room is closed to membership changes.")
    if room.organizer_id == player.id:
        fail("ORGANIZER_CANNOT_LEAVE", "The organizer must remain in the linked room.")
    membership = session.get(RoomMember, (room.id, player.id), populate_existing=True)
    if membership is None:
        fail("NOT_A_MEMBER", "This Player is not enrolled in the room.")
    session.delete(membership)
    session.flush()
    return _serialize(session, court, booking, room, now)


def my_room_membership(
    session: Session, player: User, room_id: UUID, clock: Clock = database_now
) -> dict:
    _player(player)
    court, booking, room = _locked_room(session, room_id)
    result = _serialize(
        session, court, booking, room, clock(session), viewer_id=player.id
    )
    result["is_member"] = session.get(RoomMember, (room_id, player.id)) is not None
    result["is_organizer"] = result["organizer_id"] == player.id
    return result


def close_room(
    session: Session, player: User, room_id: UUID, clock: Clock = database_now
) -> dict:
    _player(player)
    court, booking, room = _locked_room(session, room_id)
    if room.organizer_id != player.id:
        fail("NOT_ORGANIZER", "Only this room's organizer may close it.", 403)
    now = clock(session)
    # Effective time/cancellation closure is sticky; repeated closure is idempotent.
    room.closed_reason = _closure_reason(room, booking, now) or "ORGANIZER_CLOSED"
    session.flush()
    return _serialize(session, court, booking, room, now)
