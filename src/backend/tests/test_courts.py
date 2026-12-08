"""Owner/public API and schedule invariants against the isolated PostgreSQL DB."""

from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import event, select

from app.api.courts import CourtCreate, CourtPatch, SlotCreate, SlotPatch
from app.core.auth import current_user
from app.db.models import Booking, Court, MaintenanceBlock, OperatingHours, Slot, User
from app.main import app
from app.services import bookings, courts
from app.services.common import (
    LOCAL_TZ,
    get_clock,
    playing_day_bounds,
    validate_interval,
)

NOW = datetime(2030, 1, 1, tzinfo=UTC)
DAY = date(2030, 1, 2)


def clock(_):
    return NOW


def start(hour=8, minute=0, day=DAY):
    return datetime(
        day.year, day.month, day.day, hour, minute, tzinfo=LOCAL_TZ
    ).astimezone(UTC)


def court_values(**changes):
    values = {
        "name": "Draft test court",
        "sport": "badminton",
        "address": "Test venue address",
        "area": "Test area",
        "description": "Integration test court",
        "contact": "Venue contact",
        "photo_urls": [],
        "base_price_vnd": 100_000,
        "max_players": 8,
    }
    values.update(changes)
    return values


def slot_values(hour=8, minutes=60, **changes):
    values = {
        "start_at": start(hour),
        "end_at": start(hour) + timedelta(minutes=minutes),
        "price_vnd": 100_000,
    }
    values.update(changes)
    return values


@pytest.fixture
def graph(db_session):
    owner = User(firebase_uid="court-owner-" + uuid4().hex, role="owner")
    other = User(firebase_uid="other-owner-" + uuid4().hex, role="owner")
    player = User(firebase_uid="court-player-" + uuid4().hex, role="player")
    db_session.add_all([owner, other, player])
    db_session.flush()
    court = courts.create_court(db_session, owner, court_values())
    courts.replace_hours(
        db_session,
        owner,
        court.id,
        [
            {"weekday": day, "opens_minute": 360, "closes_minute": 1320}
            for day in range(7)
        ],
        clock=clock,
    )
    return owner, other, player, court


@pytest.mark.parametrize(
    "field,value",
    [
        ("base_price_vnd", 0),
        ("base_price_vnd", -1),
        ("base_price_vnd", 1.5),
        ("base_price_vnd", True),
        ("max_players", 1),
        ("max_players", 31),
        ("max_players", 2.5),
        ("max_players", True),
        ("name", " "),
        ("role", "owner"),
        ("owner_id", str(uuid4())),
    ],
)
def test_court_api_rejects_invalid_fields_and_elevation(field, value):
    with pytest.raises(ValidationError):
        CourtCreate(**court_values(**{field: value}))


@pytest.mark.parametrize(
    "day", ["0001-01-01", "2030-02-29", "2100-01-01", "9999-12-31"]
)
def test_schedule_endpoints_validate_unsupported_playing_dates(api_client, graph, day):
    owner, _, _, venue = graph
    app.dependency_overrides[current_user] = lambda: owner
    for path in (
        f"/api/courts/{venue.id}/availability",
        f"/api/owner/courts/{venue.id}/slots",
        f"/api/owner/courts/{venue.id}/maintenance",
    ):
        response = api_client.get(path, params={"date": day})
        assert response.status_code == 422
        assert response.json()["detail"][0]["loc"] == ["query", "date"]


@pytest.mark.parametrize("day", ["2000-01-01", "2032-02-29", "2099-12-31"])
def test_availability_accepts_limits_and_leap_day(api_client, graph, day):
    response = api_client.get(
        f"/api/courts/{graph[-1].id}/availability", params={"date": day}
    )
    assert response.status_code == 200
    assert response.json()["playing_date"] == day
    assert response.json()["timezone"] == "Asia/Ho_Chi_Minh"


@pytest.mark.parametrize(
    "value",
    [
        "0001-01-01T00:00:00+23:59",
        "9999-12-31T23:59:59-23:59",
        "2030-02-29T08:00:00+07:00",
    ],
)
def test_datetime_bounds_on_search_preview_and_schedule_writes(
    api_client, graph, value
):
    owner, _, _, venue = graph
    app.dependency_overrides[current_user] = lambda: owner
    bound = {"start_at": value, "end_at": start(10).isoformat()}
    prefix = f"/api/owner/courts/{venue.id}"
    responses = [
        api_client.get("/api/courts", params={"start": value}),
        api_client.get(f"/api/courts/{venue.id}/preview", params={"after": value}),
        api_client.post(f"{prefix}/slots", json={**bound, "price_vnd": 100_000}),
        api_client.post(f"{prefix}/maintenance/preview", json=bound),
        api_client.post(f"{prefix}/maintenance", json=bound),
    ]
    assert [response.status_code for response in responses] == [422] * len(responses)
    assert value not in "\n".join(response.text for response in responses)


def test_service_date_limits_allow_final_midnight_and_reject_overflow():
    with pytest.raises(HTTPException) as overflow:
        playing_day_bounds(date.max)
    assert overflow.value.status_code == 422
    assert overflow.value.detail["code"] == "DATE_OUT_OF_RANGE"
    extreme = datetime.max.replace(tzinfo=UTC)
    with pytest.raises(HTTPException) as timestamp:
        validate_interval(start(), extreme)
    assert timestamp.value.detail["code"] == "DATE_OUT_OF_RANGE"
    last_day = date(2099, 12, 31)
    lower, upper = playing_day_bounds(last_day)
    assert lower.date() == last_day and upper.date() == date(2100, 1, 1)
    final_hour = upper - timedelta(hours=1)
    assert validate_interval(final_hour, upper, slot=True) == (
        final_hour.astimezone(UTC),
        upper.astimezone(UTC),
    )


@pytest.mark.parametrize(
    "change, status, code",
    [
        ({"published": False}, 422, "INVALID_DRAFT"),
        ({"blocked": True}, 422, "INVALID_DRAFT"),
        ({"move": 24}, 422, "BATCH_DATE"),
        ({"move": -1}, 409, "BATCH_OVERLAP"),
        ({"move": -48}, 409, "SLOT_PAST"),
    ],
)
def test_batch_invalid_second_row_leaves_published_schedule_empty(
    api_client,
    db_session,
    graph,
    change,
    status,
    code,
):
    owner, _, _, venue = graph
    app.dependency_overrides[current_user] = lambda: owner
    app.dependency_overrides[get_clock] = lambda: clock
    changed = dict(change)
    second_start = start(9) + timedelta(hours=changed.pop("move", 0))
    first = slot_values()
    second = slot_values(
        start_at=second_start,
        end_at=second_start + timedelta(hours=1),
        **changed,
    )
    rows = [
        {
            **row,
            "start_at": row["start_at"].isoformat(),
            "end_at": row["end_at"].isoformat(),
        }
        for row in (first, second)
    ]
    version = venue.version
    path = f"/api/owner/courts/{venue.id}/slots"
    result = api_client.post(f"{path}/batch", json={"slots": rows})
    assert result.status_code == status and result.json()["detail"]["code"] == code
    assert api_client.get(path).json() == []
    assert db_session.get(Court, venue.id, populate_existing=True).version == version


@pytest.mark.parametrize(
    "patch, code",
    [
        ({"max_players": 31}, "INVALID_CAPACITY"),
        ({"base_price_vnd": -1}, "INVALID_PRICE"),
        ({"active": 1}, "INVALID_ACTIVE"),
        ({"name": " "}, "INVALID_COURT"),
        ({"contact": 42}, "INVALID_COURT"),
        ({"photo_urls": ["not-a-url"]}, "INVALID_PHOTOS"),
    ],
)
def test_court_service_rejects_invalid_edits_from_non_http_callers(
    db_session, graph, patch, code
):
    owner, _, _, venue = graph
    before = courts.dump_court(venue)
    with pytest.raises(HTTPException) as rejected:
        courts.update_court(db_session, owner, venue.id, patch, clock=clock)
    assert rejected.value.status_code == 422 and rejected.value.detail["code"] == code
    assert (
        courts.dump_court(db_session.get(Court, venue.id, populate_existing=True))
        == before
    )


def test_maintenance_preview_covers_multiple_days_and_rejects_changed_slots(
    api_client, db_session, graph
):
    owner, other, _, venue = graph
    app.dependency_overrides[get_clock] = lambda: clock
    app.dependency_overrides[current_user] = lambda: owner
    tomorrow = DAY + timedelta(days=1)
    path = f"/api/owner/courts/{venue.id}/maintenance"
    interval_data = {
        "start_at": start(9).isoformat(),
        "end_at": start(10, day=tomorrow).isoformat(),
    }

    def publish(hour, day):
        return courts.publish_slot(
            db_session,
            owner,
            venue.id,
            {
                "start_at": start(hour, day=day),
                "end_at": start(hour + 1, day=day),
                "price_vnd": 100_000,
            },
            clock=clock,
        )

    left = publish(8, DAY)
    first = publish(9, DAY)
    right = publish(10, tomorrow)
    preview = api_client.post(f"{path}/preview", json=interval_data)
    assert preview.status_code == 200
    initial = preview.json()
    assert [row["id"] for row in initial["slots"]] == [str(first.id)]
    assert initial["has_confirmed_booking"] is False
    assert api_client.get(path).json() == []

    second = publish(9, tomorrow)
    body = {**interval_data, "preview_revision": initial["revision"]}
    rejected = api_client.post(path, json=body)
    assert rejected.status_code == 409
    assert rejected.json()["detail"]["code"] == "MAINTENANCE_PREVIEW_CHANGED"
    assert api_client.get(path).json() == []

    app.dependency_overrides[current_user] = lambda: other
    assert api_client.post(f"{path}/preview", json=interval_data).status_code == 403
    assert api_client.post(path, json=body).status_code == 403
    app.dependency_overrides[current_user] = lambda: owner

    fresh = api_client.post(f"{path}/preview", json=interval_data).json()
    assert [row["id"] for row in fresh["slots"]] == [str(first.id), str(second.id)]
    body["preview_revision"] = fresh["revision"]
    saved = api_client.post(path, json=body)
    assert saved.status_code == 201
    assert api_client.post(path, json=body).status_code == 409
    assert [block["id"] for block in api_client.get(path).json()] == [
        saved.json()["id"]
    ]
    day_rows = [
        row
        for day in (DAY, tomorrow)
        for row in api_client.get(
            f"/api/courts/{venue.id}/availability", params={"date": day.isoformat()}
        ).json()["slots"]
    ]
    assert {row["id"]: row["status"] for row in day_rows} == {
        str(left.id): "AVAILABLE",
        str(first.id): "BLOCKED",
        str(second.id): "BLOCKED",
        str(right.id): "AVAILABLE",
    }


def test_maintenance_without_optional_revision_still_protects_bookings(
    api_client, db_session, graph
):
    owner, _, player, venue = graph
    app.dependency_overrides[get_clock] = lambda: clock
    app.dependency_overrides[current_user] = lambda: owner
    path = f"/api/owner/courts/{venue.id}/maintenance"
    interval_data = {
        "start_at": start(11).isoformat(),
        "end_at": start(12).isoformat(),
    }
    slot = courts.publish_slot(
        db_session,
        owner,
        venue.id,
        {"start_at": start(11), "end_at": start(12), "price_vnd": 100_000},
        clock=clock,
    )
    assert (
        api_client.post(f"{path}/preview", json=interval_data).json()[
            "has_confirmed_booking"
        ]
        is False
    )
    quote = bookings.review_booking(db_session, player, [slot.id], clock)
    accepted = bookings.confirm_booking(
        db_session, player, [slot.id], quote["quote"], clock
    )
    rejected = api_client.post(path, json=interval_data)
    assert rejected.status_code == 409
    assert rejected.json()["detail"]["code"] == "BOOKING_PROTECTED"
    assert api_client.get(path).json() == []
    assert (
        bookings.player_booking(db_session, player, accepted["id"], clock) == accepted
    )


def test_time_search_and_preview_evaluate_availability_in_sql(
    db_session, api_client, graph
):
    owner, _, _, court = graph
    first, second, third = courts.publish_batch(
        db_session, owner, court.id, [slot_values(h) for h in (8, 9, 10)], clock=clock
    )
    first.blocked = True
    db_session.flush()
    queries = []
    connection = db_session.connection()

    def record_query(conn, cursor, statement, parameters, context, executemany):
        if statement.lstrip().startswith("SELECT"):
            queries.append(statement)

    event.listen(connection, "before_cursor_execute", record_query)
    app.dependency_overrides[get_clock] = lambda: clock
    try:
        params = {"q": court.name, "start": first.start_at.isoformat()}
        response = api_client.get("/api/courts", params=params)
        assert response.status_code == 200
        assert [row["id"] for row in response.json()] == [str(court.id)]
        assert len(queries) == 1

        preview = api_client.get(f"/api/courts/{court.id}/preview", params=params)
        assert preview.status_code == 200
        assert [row["id"] for row in preview.json()["slots"]] == [
            str(second.id),
            str(third.id),
        ]

        first_page = api_client.get(
            f"/api/courts/{court.id}/preview", params={**params, "limit": 1}
        ).json()
        assert [row["id"] for row in first_page["slots"]] == [str(second.id)]
        second_page = api_client.get(
            f"/api/courts/{court.id}/preview",
            params={**params, "limit": 1, "after": first_page["next_after"]},
        ).json()
        assert [row["id"] for row in second_page["slots"]] == [str(third.id)]
        assert second_page["next_after"] is None
    finally:
        event.remove(connection, "before_cursor_execute", record_query)
        app.dependency_overrides.pop(get_clock, None)


def test_sport_options_are_distinct_and_include_only_active_courts(
    db_session, api_client, graph
):
    owner, _, _, _ = graph
    courts.create_court(db_session, owner, court_values(name="Another badminton court"))
    courts.create_court(db_session, owner, court_values(sport="tennis"))
    courts.create_court(db_session, owner, court_values(sport="football", active=False))
    response = api_client.get("/api/courts/sports")
    assert response.status_code == 200
    assert response.json() == ["badminton", "tennis"]


@pytest.mark.parametrize("value", [0, -1, 2.5, True, "100000"])
def test_slot_quote_requires_positive_whole_vnd(value):
    with pytest.raises(ValidationError):
        SlotCreate(**slot_values(price_vnd=value))


@pytest.mark.parametrize(
    "model,payload",
    [(CourtPatch, {}), (CourtPatch, {"name": None}), (SlotPatch, {"start_at": None})],
)
def test_patch_rejects_empty_or_null_updates(model, payload):
    with pytest.raises(ValidationError):
        model(**payload)


def test_owner_public_endpoints_and_server_guard(api_client, db_session, graph):
    owner, other, player, court = graph
    app.dependency_overrides[current_user] = lambda: owner
    app.dependency_overrides[get_clock] = lambda: clock
    response = api_client.post(
        "/api/owner/courts", json=court_values(name="A public draft court")
    )
    assert response.status_code == 201, response.text
    assert response.json()["owner_id"] == str(owner.id)
    assert response.json()["max_players"] == 8
    assert (
        api_client.get(f"/api/courts/{court.id}").json()["contact"] == "Venue contact"
    )
    assert (
        api_client.get(
            "/api/courts?q=Draft&sport=badminton&area=Test%20area"
        ).status_code
        == 200
    )
    assert api_client.get("/api/courts?q=not-found").json() == []
    app.dependency_overrides[current_user] = lambda: other
    assert (
        api_client.patch(
            f"/api/owner/courts/{court.id}", json={"name": "stolen"}
        ).status_code
        == 403
    )
    assert api_client.get(f"/api/owner/courts/{court.id}").status_code == 403
    app.dependency_overrides[current_user] = lambda: player
    assert api_client.post("/api/owner/courts", json=court_values()).status_code == 403
    assert db_session.get(Court, court.id).name == "Draft test court"


def test_publish_bounds_grid_overlap_and_hours(db_session, graph):
    owner, _, _, court = graph
    first = courts.publish_slot(
        db_session, owner, court.id, slot_values(8, 60), clock=clock
    )
    last = courts.publish_slot(
        db_session, owner, court.id, slot_values(10, 240), clock=clock
    )
    assert first.end_at - first.start_at == timedelta(minutes=60)
    assert last.end_at - last.start_at == timedelta(minutes=240)
    for values, code in [
        (
            slot_values(8, 60, start_at=start(8, 30), end_at=start(9, 30)),
            "SLOT_OVERLAP",
        ),
        (slot_values(5, 60), "OUTSIDE_HOURS"),
        (slot_values(16, 30), "slot_duration"),
        (slot_values(16, 270), "slot_duration"),
        (slot_values(16, 60, start_at=start(16, 15)), "slot_grid"),
    ]:
        with pytest.raises(HTTPException) as error, db_session.begin_nested():
            courts.publish_slot(db_session, owner, court.id, values, clock=clock)
        assert error.value.detail["code"] == code
    assert (
        len(db_session.scalars(select(Slot).where(Slot.court_id == court.id)).all())
        == 2
    )


def test_slot_day_midnight_and_aware_instants(db_session, graph):
    owner, _, _, court = graph
    courts.replace_hours(
        db_session,
        owner,
        court.id,
        [
            {"weekday": day, "opens_minute": 0, "closes_minute": 1440}
            for day in range(7)
        ],
        clock=clock,
    )
    slot = courts.publish_slot(
        db_session, owner, court.id, slot_values(23, 60), clock=clock
    )
    assert courts.dump_slot(slot)["playing_date"] == DAY
    with pytest.raises(HTTPException) as error:
        courts.publish_slot(
            db_session, owner, court.id, slot_values(22, 180), clock=clock
        )
    assert error.value.detail["code"] == "slot_date"
    with pytest.raises(HTTPException) as error:
        courts.publish_slot(
            db_session,
            owner,
            court.id,
            slot_values(start_at=datetime(2030, 1, 2, 8)),
            clock=clock,
        )
    assert error.value.status_code == 422


def test_effective_availability_block_maintenance_unpublish_and_past(db_session, graph):
    owner, _, _, court = graph
    available = courts.publish_slot(
        db_session, owner, court.id, slot_values(8), clock=clock
    )
    blocked = courts.publish_slot(
        db_session, owner, court.id, slot_values(10, blocked=True), clock=clock
    )
    maintenance_slot = courts.publish_slot(
        db_session, owner, court.id, slot_values(12), clock=clock
    )
    unpublished = courts.publish_slot(
        db_session, owner, court.id, slot_values(14), clock=clock
    )
    courts.update_slot(
        db_session, owner, unpublished.id, {"published": False}, clock=clock
    )
    maintenance = courts.add_maintenance(
        db_session,
        owner,
        court.id,
        {"start_at": start(12, 30), "end_at": start(13)},
        clock=clock,
    )
    response = courts.availability(db_session, court.id, DAY, clock=clock)
    states = {row["id"]: row["status"] for row in response["slots"]}
    assert states == {
        available.id: "AVAILABLE",
        blocked.id: "BLOCKED",
        maintenance_slot.id: "BLOCKED",
    }
    assert response["maintenance"][0]["id"] == maintenance.id
    states = {
        row["id"]: row["status"]
        for row in courts.availability(
            db_session, court.id, DAY, clock=lambda _: start(8)
        )["slots"]
    }
    assert states[available.id] == "BLOCKED"
    courts.remove_maintenance(db_session, owner, maintenance.id, clock=clock)
    assert db_session.get(MaintenanceBlock, maintenance.id) is None


def test_protected_booking_preserves_slot_schedule_price_and_status(db_session, graph):
    owner, _, player, court = graph
    slot = courts.publish_slot(db_session, owner, court.id, slot_values(), clock=clock)
    booking = Booking(
        court_id=court.id,
        player_id=player.id,
        start_at=slot.start_at,
        end_at=slot.end_at,
        status="CONFIRMED",
        total_price_vnd=100_000,
    )
    db_session.add(booking)
    db_session.flush()
    operations = [
        lambda: courts.update_slot(
            db_session, owner, slot.id, {"price_vnd": 200_000}, clock=clock
        ),
        lambda: courts.update_slot(
            db_session, owner, slot.id, {"published": False}, clock=clock
        ),
        lambda: courts.replace_hours(db_session, owner, court.id, [], clock=clock),
        lambda: courts.add_maintenance(
            db_session,
            owner,
            court.id,
            {"start_at": start(8, 30), "end_at": start(9, 30)},
            clock=clock,
        ),
    ]
    for operation in operations:
        with pytest.raises(HTTPException), db_session.begin_nested():
            operation()
    assert db_session.get(Slot, slot.id).price_vnd == 100_000
    assert db_session.get(Slot, slot.id).published is True
    assert db_session.get(Booking, booking.id).status == "CONFIRMED"
    assert db_session.get(OperatingHours, (court.id, DAY.weekday())).opens_minute == 360
    courts.update_court(db_session, owner, court.id, {"active": False}, clock=clock)
    assert booking.status == "CONFIRMED"
    with pytest.raises(HTTPException) as error:
        courts.public_court(db_session, court.id)
    assert error.value.status_code == 404


@pytest.mark.parametrize(
    "windows",
    [
        [{"weekday": 7, "opens_minute": 0, "closes_minute": 1440}],
        [{"weekday": 1, "opens_minute": -1, "closes_minute": 600}],
        [{"weekday": 1, "opens_minute": 600, "closes_minute": 600}],
        [{"weekday": 1, "opens_minute": 0, "closes_minute": 1440}] * 2,
    ],
)
def test_invalid_hours_preserve_existing_schedule(db_session, graph, windows):
    owner, _, _, court = graph
    with pytest.raises(HTTPException):
        courts.replace_hours(db_session, owner, court.id, windows, clock=clock)
    assert db_session.get(OperatingHours, (court.id, 1)).opens_minute == 360


def test_bookable_slot_edits_bump_versions_and_reject_new_maintenance(
    db_session, graph
):
    owner, other, player, court = graph
    slot = courts.publish_slot(db_session, owner, court.id, slot_values(), clock=clock)
    old_court_version, old_slot_version = court.version, slot.version
    courts.update_slot(db_session, owner, slot.id, {"price_vnd": 150_000}, clock=clock)
    assert court.version == old_court_version + 1
    assert slot.version == old_slot_version + 1
    assert slot.price_vnd == 150_000
    for actor in (other, player):
        with pytest.raises(HTTPException) as error:
            courts.update_slot(
                db_session, actor, slot.id, {"blocked": True}, clock=clock
            )
        assert error.value.status_code == 403
    courts.add_maintenance(
        db_session,
        owner,
        court.id,
        {"start_at": start(10), "end_at": start(11)},
        clock=clock,
    )
    with pytest.raises(HTTPException) as error:
        courts.publish_slot(db_session, owner, court.id, slot_values(10), clock=clock)
    assert error.value.detail["code"] == "MAINTENANCE_CONFLICT"


def test_rejected_slot_edit_does_not_dirty_row_or_autoflush_on_next_query(
    db_session, graph
):
    owner, _, _, court = graph
    first = courts.publish_slot(
        db_session, owner, court.id, slot_values(8), clock=clock
    )
    courts.publish_slot(db_session, owner, court.id, slot_values(10), clock=clock)
    original = (
        first.start_at,
        first.end_at,
        first.price_vnd,
        first.version,
        court.version,
    )
    with pytest.raises(HTTPException) as error:
        courts.update_slot(
            db_session,
            owner,
            first.id,
            {"start_at": start(10, 30), "end_at": start(11, 30), "price_vnd": 200_000},
            clock=clock,
        )
    assert error.value.detail["code"] == "SLOT_OVERLAP"
    # This SELECT can autoflush: rejection must leave the Session safe even if a
    # caller catches the service's HTTPException inside its own transaction.
    saved = db_session.scalar(
        select(Slot)
        .where(Slot.id == first.id)
        .execution_options(populate_existing=True)
    )
    assert (
        saved.start_at,
        saved.end_at,
        saved.price_vnd,
        saved.version,
        court.version,
    ) == original


def test_non_grid_operating_hours_still_allow_grid_aligned_slots(db_session, graph):
    owner, _, _, court = graph
    courts.replace_hours(
        db_session,
        owner,
        court.id,
        [{"weekday": DAY.weekday(), "opens_minute": 375, "closes_minute": 1325}],
        clock=clock,
    )
    slot = courts.publish_slot(db_session, owner, court.id, slot_values(8), clock=clock)
    assert slot.start_at == start(8)


def test_owner_readback_includes_unpublished_slots_and_inactive_court_after_reload(
    api_client, db_session, graph
):
    owner, other, player, court = graph
    day_two = DAY + timedelta(days=1)
    published = courts.publish_slot(
        db_session, owner, court.id, slot_values(8), clock=clock
    )
    unpublished = courts.publish_slot(
        db_session, owner, court.id, slot_values(10), clock=clock
    )
    courts.update_slot(
        db_session,
        owner,
        unpublished.id,
        {"published": False, "blocked": True},
        clock=clock,
    )
    later = courts.publish_slot(
        db_session,
        owner,
        court.id,
        {
            "start_at": start(8, day=day_two),
            "end_at": start(9, day=day_two),
            "price_vnd": 120_000,
        },
        clock=clock,
    )
    block = courts.add_maintenance(
        db_session,
        owner,
        court.id,
        {"start_at": start(12), "end_at": start(13)},
        clock=clock,
    )
    later_block = courts.add_maintenance(
        db_session,
        owner,
        court.id,
        {"start_at": start(12, day=day_two), "end_at": start(13, day=day_two)},
        clock=clock,
    )
    courts.update_court(db_session, owner, court.id, {"active": False}, clock=clock)
    court_id, slot_ids = court.id, [published.id, unpublished.id, later.id]
    block_ids = [block.id, later_block.id]
    app.dependency_overrides[current_user] = lambda: owner
    app.dependency_overrides[get_clock] = lambda: clock
    db_session.expire_all()
    assert (
        api_client.get(f"/api/courts/{court_id}/availability?date={DAY}").status_code
        == 404
    )
    response = api_client.get(f"/api/owner/courts/{court_id}/slots")
    assert response.status_code == 200
    assert [row["id"] for row in response.json()] == [str(value) for value in slot_ids]
    assert response.json()[1]["published"] is False
    assert response.json()[1]["blocked"] is True
    assert response.json()[0]["status"] == "BLOCKED"
    assert response.json()[0]["blocked_reason"] == "COURT_INACTIVE"
    filtered = api_client.get(f"/api/owner/courts/{court_id}/slots?date={DAY}").json()
    assert [row["id"] for row in filtered] == [str(value) for value in slot_ids[:2]]
    response = api_client.get(f"/api/owner/courts/{court_id}/maintenance")
    assert response.status_code == 200
    assert [row["id"] for row in response.json()] == [str(value) for value in block_ids]
    filtered = api_client.get(
        f"/api/owner/courts/{court_id}/maintenance?date={DAY}"
    ).json()
    assert [row["id"] for row in filtered] == [str(block_ids[0])]

    def use_identity(user):
        app.dependency_overrides[current_user] = lambda: user

    for actor in (other, player):
        use_identity(actor)
        assert api_client.get(f"/api/owner/courts/{court_id}/slots").status_code == 403
        assert (
            api_client.get(f"/api/owner/courts/{court_id}/maintenance").status_code
            == 403
        )


def test_owner_maintenance_date_filter_uses_local_day_overlap_and_exclusive_end(
    api_client, db_session, graph
):
    owner, _, _, court = graph
    midnight = start(0)
    previous_day = courts.add_maintenance(
        db_session,
        owner,
        court.id,
        {"start_at": midnight - timedelta(hours=2), "end_at": midnight},
        clock=clock,
    )
    spans_start = courts.add_maintenance(
        db_session,
        owner,
        court.id,
        {
            "start_at": midnight - timedelta(minutes=30),
            "end_at": midnight + timedelta(minutes=30),
        },
        clock=clock,
    )
    next_day = courts.add_maintenance(
        db_session,
        owner,
        court.id,
        {
            "start_at": midnight + timedelta(days=1),
            "end_at": midnight + timedelta(days=1, hours=1),
        },
        clock=clock,
    )
    app.dependency_overrides[current_user] = lambda: owner
    rows = api_client.get(f"/api/owner/courts/{court.id}/maintenance?date={DAY}").json()
    assert [row["id"] for row in rows] == [str(spans_start.id)]
    assert str(previous_day.id) not in {row["id"] for row in rows}
    assert str(next_day.id) not in {row["id"] for row in rows}
