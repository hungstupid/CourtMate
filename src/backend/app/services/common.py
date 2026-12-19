from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import case, func, literal_column, or_, select
from sqlalchemy.orm import Session
from sqlalchemy.sql.elements import ColumnElement

from app.db.models import (
    Booking,
    Court,
    MaintenanceBlock,
    OperatingHours,
    Slot,
    SlotClaim,
    User,
)

LOCAL_TZ = ZoneInfo("Asia/Ho_Chi_Minh")
FIRST_PLAYING_DAY = date(2000, 1, 1)
LAST_PLAYING_DAY = date(2099, 12, 31)
_FIRST_INSTANT = datetime.combine(FIRST_PLAYING_DAY, datetime.min.time(), LOCAL_TZ)
_CLOSING_INSTANT = datetime.combine(
    LAST_PLAYING_DAY + timedelta(days=1), datetime.min.time(), LOCAL_TZ
)
Clock = Callable[[Session], datetime]


def supported_day(day: date) -> date:
    if not FIRST_PLAYING_DAY <= day <= LAST_PLAYING_DAY:
        raise ValueError("Use a playing date between 2000-01-01 and 2099-12-31.")
    return day


def supported_instant(value: datetime) -> datetime:
    # The final playing day can have a slot that ends at the following midnight.
    if not _FIRST_INSTANT <= value <= _CLOSING_INSTANT:
        raise ValueError("Use Vietnam time between 2000-01-01 and 2100-01-01 00:00.")
    return value


def fail(code: str, message: str, status: int = 409, **details) -> None:
    raise HTTPException(status, {"code": code, "message": message, **details})


def database_now(session: Session) -> datetime:
    return session.scalar(select(func.clock_timestamp()))


def get_clock() -> Clock:
    return database_now


def lock_court(session: Session, court_id: UUID, owner: User | None = None) -> Court:
    court = session.scalar(
        select(Court)
        .where(Court.id == court_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if court is None:
        fail("court_not_found", "Court not found.", 404)
    if owner and (owner.role != "owner" or court.owner_id != owner.id):
        fail("court_forbidden", "This court belongs to another Court Owner.", 403)
    return court


def overlaps(
    start: datetime, end: datetime, other_start: datetime, other_end: datetime
) -> bool:
    return start < other_end and other_start < end


def playing_date(start: datetime) -> date:
    return start.astimezone(LOCAL_TZ).date()


def playing_day_bounds(day: date) -> tuple[datetime, datetime]:
    try:
        supported_day(day)
    except ValueError as error:
        fail("DATE_OUT_OF_RANGE", str(error), 422)
    lower = datetime.combine(day, datetime.min.time(), LOCAL_TZ)
    return lower, lower + timedelta(days=1)


def validate_interval(
    start: datetime, end: datetime, slot: bool = False
) -> tuple[datetime, datetime]:
    if (
        start.tzinfo is None
        or start.utcoffset() is None
        or end.tzinfo is None
        or end.utcoffset() is None
    ):
        fail("timezone_required", "Use timezone-aware start/end timestamps.", 422)
    try:
        supported_instant(start)
        supported_instant(end)
    except ValueError as error:
        fail("DATE_OUT_OF_RANGE", str(error), 422)
    start, end = start.astimezone(UTC), end.astimezone(UTC)
    if end <= start:
        fail("invalid_interval", "End must be later than start.", 422)
    if slot:
        if any(
            t.second or t.microsecond or t.minute % 30
            for t in (start.astimezone(LOCAL_TZ), end.astimezone(LOCAL_TZ))
        ):
            fail("slot_grid", "Slot boundaries must align to 30 minutes.", 422)
        if not timedelta(minutes=60) <= end - start <= timedelta(minutes=240):
            fail("slot_duration", "Each slot must last 60–240 minutes.", 422)
        if playing_date(start) != playing_date(end - timedelta(microseconds=1)):
            fail("slot_date", "A slot must stay within one local playing day.", 422)
    return start, end


def in_hours(session: Session, court: Court, start: datetime, end: datetime) -> bool:
    start, end = start.astimezone(LOCAL_TZ), end.astimezone(LOCAL_TZ)
    if start.date() != (end - timedelta(microseconds=1)).date():
        return False
    window = session.get(
        OperatingHours, (court.id, start.weekday()), populate_existing=True
    )
    if window is None:
        return False
    midnight = datetime.combine(start.date(), datetime.min.time(), LOCAL_TZ)
    return midnight + timedelta(
        minutes=window.opens_minute
    ) <= start and end <= midnight + timedelta(minutes=window.closes_minute)


def slot_state_code(now: datetime) -> ColumnElement[str]:
    """Evaluate a persisted slot in a query with Slot and its Court in scope."""
    claimed = select(1).where(SlotClaim.slot_id == Slot.id).correlate(Slot).exists()
    booked = (
        select(1)
        .where(
            Booking.court_id == Slot.court_id,
            Booking.status == "CONFIRMED",
            Booking.start_at < Slot.end_at,
            Booking.end_at > Slot.start_at,
        )
        .correlate(Slot)
        .exists()
    )
    maintenance = (
        select(1)
        .where(
            MaintenanceBlock.court_id == Slot.court_id,
            MaintenanceBlock.start_at < Slot.end_at,
            MaintenanceBlock.end_at > Slot.start_at,
        )
        .correlate(Slot)
        .exists()
    )
    local_start = func.timezone(str(LOCAL_TZ), Slot.start_at)
    local_end = func.timezone(str(LOCAL_TZ), Slot.end_at)
    midnight = func.date_trunc("day", local_start)
    minute = literal_column("INTERVAL '1 minute'")
    within_hours = (
        select(1)
        .where(
            OperatingHours.court_id == Slot.court_id,
            OperatingHours.weekday == func.extract("isodow", local_start) - 1,
            local_start >= midnight + OperatingHours.opens_minute * minute,
            local_end <= midnight + OperatingHours.closes_minute * minute,
        )
        .correlate(Slot)
        .exists()
    )
    return case(
        (or_(claimed, booked), "BOOKED"),
        (maintenance, "MAINTENANCE"),
        (Slot.blocked.is_(True), "OWNER_BLOCKED"),
        (Court.active.is_(False), "COURT_INACTIVE"),
        (Slot.published.is_(False), "UNPUBLISHED"),
        (Slot.start_at <= now, "STARTED"),
        (~within_hours, "OUTSIDE_HOURS"),
        else_="AVAILABLE",
    )


def slot_state(session: Session, court: Court, slot: Slot, now: datetime) -> str:
    code = session.scalar(
        select(slot_state_code(now))
        .select_from(Slot)
        .join(Court, Court.id == Slot.court_id)
        .where(Slot.id == slot.id, Court.id == court.id)
    )
    if code in {"MAINTENANCE", "OWNER_BLOCKED"}:
        return "BLOCKED"
    if code in {"BOOKED", "AVAILABLE"}:
        return code
    return "UNAVAILABLE"
