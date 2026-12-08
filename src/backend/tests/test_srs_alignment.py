"""Regressions for the 10 November SRS, not the previous draft baseline."""

import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from datetime import timedelta
from threading import Barrier

import firebase_admin
import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from test_core_api import START, create_court
from test_core_api import committed_api as committed_api
from test_identity import emulator_token

from app.core import auth as identity_auth
from app.db.models import (
    Booking,
    BookingSlot,
    Court,
    Room,
    RoomMember,
    Slot,
    SlotClaim,
    SlotOffer,
    User,
)
from app.main import app
from app.services.common import get_clock


def snapshot(engine, *models):
    with Session(engine) as session:
        return tuple(
            session.execute(select(table).order_by(*table.primary_key.columns)).all()
            for table in (model.__table__ for model in models)
        )


def test_twelve_first_authenticated_requests_use_one_firebase_app(
    committed_api, monkeypatch
):
    client, actor = committed_api
    owner = actor("owner")
    name = "first-auth-" + uuid.uuid4().hex
    monkeypatch.setattr(identity_auth, "FIREBASE_APP_NAME", name)
    initialize_app = firebase_admin.initialize_app
    initialized = []
    ready = Barrier(12, timeout=10)

    def delayed_initialize(*args, **kwargs):
        initialized.append(kwargs["name"])
        time.sleep(0.08)
        return initialize_app(*args, **kwargs)

    def first_request(_):
        ready.wait()
        return client.get("/api/me", headers=owner)

    monkeypatch.setattr(firebase_admin, "initialize_app", delayed_initialize)
    try:
        with ThreadPoolExecutor(max_workers=12) as workers:
            responses = list(workers.map(first_request, range(12)))
        assert [response.status_code for response in responses] == [200] * 12
        assert {response.json()["role"] for response in responses} == {"owner"}
        assert len({response.json()["firebase_uid"] for response in responses}) == 1
        assert initialized == [name]
    finally:
        with suppress(ValueError):
            firebase_admin.delete_app(firebase_admin.get_app(name))


def test_initial_roles_are_validated_once_and_profile_cannot_escalate(api_client):
    for role in ["player", "owner"]:
        token, _ = emulator_token()
        headers = {"Authorization": f"Bearer {token}"}
        assert api_client.get("/api/me", headers=headers).status_code == 403
        for invalid in ["admin", ["player", "owner"], None]:
            assert (
                api_client.post(
                    "/api/register", headers=headers, json={"role": invalid}
                ).status_code
                == 422
            )
        registered = api_client.post(
            "/api/register", headers=headers, json={"role": role}
        )
        assert registered.status_code == 201 and registered.json()["role"] == role
        assert (
            api_client.post(
                "/api/register", headers=headers, json={"role": role}
            ).json()["id"]
            == registered.json()["id"]
        )
        other = "owner" if role == "player" else "player"
        assert (
            api_client.post(
                "/api/register", headers=headers, json={"role": other}
            ).status_code
            == 409
        )
        assert (
            api_client.patch(
                "/api/profile",
                headers=headers,
                json={
                    "display_name": "Test",
                    "contact_preferences": "Email only",
                    "role": other,
                },
            ).status_code
            == 422
        )
        valid = {
            "display_name": "  CourtMate user  ",
            "contact_preferences": "Email only",
        }
        assert (
            api_client.patch("/api/profile", headers=headers, json=valid).status_code
            == 200
        )
        profile = api_client.get("/api/profile", headers=headers).json()
        assert profile["display_name"] == "CourtMate user" and profile["role"] == role
        assert profile["registration_email"].endswith("@courtmate.test")
        assert (
            api_client.patch(
                "/api/profile",
                headers=headers,
                json={**valid, "display_name": "x" * 101},
            ).status_code
            == 422
        )
        assert api_client.get("/api/profile", headers=headers).json() == profile


@pytest.mark.parametrize("role", ["player", "owner"])
def test_profile_exact_limits_and_protected_fields(committed_api, role):
    client, actor = committed_api
    headers = actor(role)
    original = client.get("/api/profile", headers=headers).json()
    fields = {"display_name": "ê" * 100, "contact_preferences": "đ" * 500}
    saved = client.patch("/api/profile", headers=headers, json=fields)
    assert saved.status_code == 200
    expected = {**original, **fields}
    assert saved.json() == expected
    for changes in (
        {"contact_preferences": "đ" * 501},
        {"registration_email": "not-the-registered-address@example.test"},
        {"role": "owner" if role == "player" else "player"},
    ):
        denied = client.patch(
            "/api/profile", headers=headers, json={**fields, **changes}
        )
        assert denied.status_code == 422
        assert all("input" not in error for error in denied.json()["detail"])
        assert client.get("/api/profile", headers=headers).json() == expected


@pytest.mark.parametrize("capacity", [2, 30])
def test_tc033_court_capacity_endpoints_accept_both_boundaries(committed_api, capacity):
    client, actor = committed_api
    owner = actor("owner")
    result = client.post(
        "/api/owner/courts",
        headers=owner,
        json={
            "name": "Capacity boundary",
            "sport": "Cầu lông",
            "address": "Test address",
            "area": "Test area",
            "description": "Court capacity boundary fixture",
            "base_price_vnd": 120_000,
            "max_players": capacity,
        },
    )
    assert result.status_code == 201 and result.json()["max_players"] == capacity
    court_id = result.json()["id"]
    changed = 32 - capacity
    response = client.patch(
        f"/api/owner/courts/{court_id}", headers=owner, json={"max_players": changed}
    )
    assert response.status_code == 200 and response.json()["max_players"] == changed
    assert client.get(f"/api/courts/{court_id}").json()["max_players"] == changed


def publish(client, owner, court, hours=1):
    return client.post(
        f"/api/owner/courts/{court}/slots/batch",
        headers=owner,
        json={
            "slots": [
                {
                    "start_at": (START + timedelta(hours=i)).isoformat(),
                    "end_at": (START + timedelta(hours=i + 1)).isoformat(),
                    "price_vnd": 120_000,
                }
                for i in range(hours)
            ]
        },
    )


def test_booking_role_and_owner_read_matrix_preserves_protected_records(
    committed_api, database_engine
):
    client, actor = committed_api
    owner, other_owner, player = [actor(role) for role in ("owner", "owner", "player")]
    court = create_court(client, owner)
    slot = publish(client, owner, court).json()[0]
    free_slot = publish(client, other_owner, create_court(client, other_owner)).json()[
        0
    ]
    selected = {"slot_ids": [slot["id"]]}
    review = client.post("/api/bookings/review", headers=player, json=selected).json()
    booking = client.post(
        "/api/bookings", headers=player, json={**selected, "quote": review["quote"]}
    ).json()
    private_id = booking["id"]
    assert [
        b["id"] for b in client.get("/api/owner/bookings", headers=owner).json()
    ] == [private_id]
    assert client.get("/api/owner/bookings", headers=other_owner).json() == []
    assert (
        client.get(f"/api/owner/bookings/{private_id}", headers=owner).status_code
        == 200
    )
    protected = (Booking, BookingSlot, Slot, SlotClaim, User)
    before = snapshot(database_engine, *protected)
    pending = {"slot_ids": [free_slot["id"]]}
    quote = client.post("/api/bookings/review", headers=player, json=pending).json()[
        "quote"
    ]
    for headers, status in (({}, 401), (owner, 403), (other_owner, 403)):
        assert (
            client.post(
                "/api/bookings/review", headers=headers, json=pending
            ).status_code
            == status
        )
        denied = client.post(
            "/api/bookings", headers=headers, json={**pending, "quote": quote}
        )
        assert denied.status_code == status
        assert private_id not in denied.text and "player_id" not in denied.text
        assert snapshot(database_engine, *protected) == before
    for headers, status in (({}, 401), (player, 403), (other_owner, 403)):
        denied = client.get(f"/api/owner/bookings/{private_id}", headers=headers)
        assert denied.status_code == status
        assert private_id not in denied.text and "registration_email" not in denied.text
        assert snapshot(database_engine, *protected) == before
    public = client.get(
        f"/api/courts/{court}/availability", params={"date": "2035-01-02"}
    )
    assert public.status_code == 200 and public.json()["slots"][0]["status"] == "BOOKED"
    assert private_id not in public.text and "registration_email" not in public.text
    assert snapshot(database_engine, *protected) == before


def test_missing_resources_report_not_found_without_writing(
    committed_api, database_engine
):
    client, actor = committed_api
    owner, player = actor("owner"), actor("player")
    absent = uuid.uuid4()
    protected = (
        User,
        Court,
        Slot,
        SlotOffer,
        Booking,
        BookingSlot,
        SlotClaim,
        Room,
        RoomMember,
    )
    before = snapshot(database_engine, *protected)
    for method, path, headers, body in (
        ("GET", f"/api/owner/courts/{absent}/slots", owner, None),
        ("PATCH", f"/api/owner/slots/{absent}", owner, {"price_vnd": 110_000}),
        ("DELETE", f"/api/owner/maintenance/{absent}", owner, None),
        ("GET", f"/api/owner/slots/{absent}/offers", owner, None),
        ("POST", f"/api/owner/offers/{absent}/cancel", owner, None),
        ("GET", f"/api/owner/bookings/{absent}", owner, None),
        ("POST", "/api/bookings/review", player, {"slot_ids": [str(absent)]}),
        ("GET", f"/api/bookings/{absent}", player, None),
        ("POST", f"/api/bookings/{absent}/cancel", player, None),
        ("POST", f"/api/bookings/{absent}/room", player, {"capacity": 4}),
        ("GET", f"/api/rooms/{absent}", {}, None),
        ("POST", f"/api/rooms/{absent}/join", player, None),
    ):
        result = client.request(method, path, headers=headers, json=body)
        assert result.status_code == 404, (method, path)
        assert str(absent) not in result.text
        assert snapshot(database_engine, *protected) == before


@pytest.mark.parametrize("hours_before", [6, 7])
def test_tc030_cancel_composite_booking_preserves_three_room_members(
    committed_api, database_engine, hours_before
):
    client, actor = committed_api
    owner = actor("owner")
    organizer, member_one, member_two, late = [actor("player") for _ in range(4)]
    court = create_court(client, owner)
    slots = publish(client, owner, court, 2).json()
    selected = {"slot_ids": [slot["id"] for slot in slots]}
    review = client.post(
        "/api/bookings/review", headers=organizer, json=selected
    ).json()
    booking = client.post(
        "/api/bookings", headers=organizer, json={**selected, "quote": review["quote"]}
    ).json()
    room = client.post(
        f"/api/bookings/{booking['id']}/room", headers=organizer, json={"capacity": 4}
    ).json()
    for member in (member_one, member_two):
        assert (
            client.post(f"/api/rooms/{room['id']}/join", headers=member).status_code
            == 200
        )
    members, accepted_slots = snapshot(database_engine, RoomMember, BookingSlot)
    assert len(members) == 3
    app.dependency_overrides[get_clock] = lambda: (
        lambda _: START - timedelta(hours=hours_before)
    )
    response = client.post(f"/api/bookings/{booking['id']}/cancel", headers=organizer)
    assert response.status_code == 200 and response.json()["status"] == "CANCELLED"
    assert response.json()["total_price_vnd"] == 240_000
    assert snapshot(database_engine, SlotClaim) == ([],)
    availability = client.get(
        f"/api/courts/{court}/availability", params={"date": "2035-01-02"}
    ).json()
    assert [slot["status"] for slot in availability["slots"]] == ["AVAILABLE"] * 2
    closed = client.get(f"/api/rooms/{room['id']}").json()
    assert (closed["status"], closed["closed_reason"], closed["member_count"]) == (
        "CLOSED",
        "BOOKING_CANCELLED",
        3,
    )
    denied = client.post(f"/api/rooms/{room['id']}/join", headers=late)
    assert (
        denied.status_code == 409 and denied.json()["detail"]["code"] == "ROOM_CLOSED"
    )
    assert snapshot(database_engine, RoomMember, BookingSlot) == (
        members,
        accepted_slots,
    )


def test_tc031_earlier_cancel_view_and_client_timestamp_cannot_extend_cutoff(
    committed_api, database_engine
):
    client, actor = committed_api
    owner, player = actor("owner"), actor("player")
    court = create_court(client, owner)
    slots = publish(client, owner, court, 2).json()
    selected = {"slot_ids": [slot["id"] for slot in slots]}
    review = client.post("/api/bookings/review", headers=player, json=selected).json()
    booking = client.post(
        "/api/bookings", headers=player, json={**selected, "quote": review["quote"]}
    ).json()
    room = client.post(
        f"/api/bookings/{booking['id']}/room", headers=player, json={"capacity": 4}
    ).json()
    path = f"/api/bookings/{booking['id']}"
    clock = START - timedelta(hours=6, seconds=1)
    app.dependency_overrides[get_clock] = lambda: lambda _: clock
    assert client.get(path, headers=player).json()["can_cancel"] is True
    protected = (Booking, BookingSlot, SlotClaim, Slot, Room, RoomMember)
    before = snapshot(database_engine, *protected)
    clock += timedelta(seconds=2)
    for body in ({}, {"received_at": (START - timedelta(hours=7)).isoformat()}):
        result = client.post(f"{path}/cancel", headers=player, json=body)
        assert result.status_code == 409
        assert result.json()["detail"]["code"] == "CANCELLATION_TOO_LATE"
        assert snapshot(database_engine, *protected) == before
    refreshed = client.get(path, headers=player).json()
    assert (
        refreshed["can_cancel"] is False
        and "six hours" in refreshed["cancellation_reason"]
    )
    assert client.get(f"/api/rooms/{room['id']}").json()["status"] == "OPEN"


def test_search_address_optional_bounds_preview_and_atomic_batch(
    committed_api, database_engine
):
    client, actor = committed_api
    owner = actor("owner")
    court = create_court(client, owner)
    assert (
        client.patch(
            f"/api/owner/courts/{court}",
            headers=owner,
            json={"address": "12 Đường số 8, Thủ Đức", "area": "Thủ Đức"},
        ).status_code
        == 200
    )
    published = publish(client, owner, court, 4)
    assert published.status_code == 201 and len(published.json()) == 4
    bounds = {
        "start": (START + timedelta(hours=1)).isoformat(),
        "end": (START + timedelta(hours=3)).isoformat(),
    }
    assert any(
        c["id"] == court
        for c in client.get(
            "/api/courts", params={"area": "  thủ đức  ", **bounds}
        ).json()
    )
    for params, count in [
        ({}, 4),
        (bounds, 2),
        ({"start": bounds["start"]}, 3),
        ({"end": bounds["end"]}, 3),
    ]:
        rows = client.get(f"/api/courts/{court}/preview", params=params).json()["slots"]
        assert len(rows) == count and all(row["status"] == "AVAILABLE" for row in rows)
    assert (
        client.get(
            "/api/courts", params={"start": bounds["end"], "end": bounds["start"]}
        ).status_code
        == 422
    )
    assert client.get("/api/courts", params={"start": "invalid"}).status_code == 422
    assert not any(
        c["id"] == court
        for c in client.get(
            "/api/courts", params={"area": "no-matching-location"}
        ).json()
    )
    # A valid first row and conflicting second row must publish nothing.
    result = client.post(
        f"/api/owner/courts/{court}/slots/batch",
        headers=owner,
        json={
            "slots": [
                {
                    "start_at": (START + timedelta(hours=5)).isoformat(),
                    "end_at": (START + timedelta(hours=6)).isoformat(),
                    "price_vnd": 120_000,
                },
                {
                    "start_at": START.isoformat(),
                    "end_at": (START + timedelta(hours=1)).isoformat(),
                    "price_vnd": 120_000,
                },
            ]
        },
    )
    assert result.status_code == 409
    with Session(database_engine) as session:
        assert (
            session.scalar(
                select(func.count())
                .select_from(Slot)
                .where(Slot.court_id == uuid.UUID(court))
            )
            == 4
        )


@pytest.mark.parametrize("capacity", [2, 3])
def test_manual_room_closure_preserves_membership_and_booking(
    committed_api, database_engine, capacity
):
    client, actor = committed_api
    owner, organizer, member, stranger = [
        actor(role) for role in ["owner", "player", "player", "player"]
    ]
    court = create_court(client, owner)
    slot = publish(client, owner, court).json()[0]
    selection = {"slot_ids": [slot["id"]]}
    quote = client.post(
        "/api/bookings/review", headers=organizer, json=selection
    ).json()
    booking = client.post(
        "/api/bookings", headers=organizer, json={**selection, "quote": quote["quote"]}
    ).json()
    room = client.post(
        f"/api/bookings/{booking['id']}/room",
        headers=organizer,
        json={"capacity": capacity},
    ).json()
    path = f"/api/rooms/{room['id']}"
    assert client.post(path + "/join", headers=member).status_code == 200
    for headers in [{}, owner, stranger, member]:
        assert client.post(path + "/close", headers=headers).status_code in [401, 403]
    before = client.get(f"/api/bookings/{booking['id']}", headers=organizer).json()
    assert client.get(path + "/membership", headers=member).json()["is_member"] is True
    closed = client.post(path + "/close", headers=organizer)
    assert closed.status_code == 200 and closed.json()["status"] == "CLOSED"
    assert closed.json()["member_count"] == 2
    assert client.post(path + "/close", headers=organizer).json() == closed.json()
    assert (
        client.get(f"/api/bookings/{booking['id']}", headers=organizer).json() == before
    )
    assert client.post(path + "/join", headers=stranger).status_code == 409
    assert client.post(path + "/leave", headers=member).status_code == 409
    assert (
        client.post(
            f"/api/bookings/{booking['id']}/room",
            headers=organizer,
            json={"capacity": capacity},
        ).status_code
        == 409
    )
    assert client.get("/api/rooms", params={"location": "test ADDRESS"}).json()
    assert not client.get(
        "/api/rooms", params={"location": "nothing-matches-here"}
    ).json()
    with Session(database_engine) as session:
        assert session.get(Booking, uuid.UUID(booking["id"])).status == "CONFIRMED"
        assert (
            session.scalar(
                select(func.count())
                .select_from(RoomMember)
                .where(RoomMember.room_id == uuid.UUID(room["id"]))
            )
            == 2
        )


def test_offer_api_validation_ownership_and_state_confirmation(
    committed_api, database_engine
):
    client, actor = committed_api
    owner, other_owner, player = [actor(role) for role in ["owner", "owner", "player"]]
    court = create_court(client, owner)
    slot = publish(client, owner, court).json()[0]
    path = f"/api/owner/slots/{slot['id']}/offers"
    body = {"mode": "automatic", "price_vnd": 90_000, "lead_hours": 3}
    initial = snapshot(database_engine, Court, Slot, SlotOffer, Booking, SlotClaim)
    for headers, status in [({}, 401), (player, 403), (other_owner, 403)]:
        assert client.post(path, headers=headers, json=body).status_code == status
        assert (
            snapshot(database_engine, Court, Slot, SlotOffer, Booking, SlotClaim)
            == initial
        )
    for value in [0, -1, 25, "not-a-number", True]:
        assert (
            client.post(
                path, headers=owner, json={**body, "lead_hours": value}
            ).status_code
            == 422
        )
    for price in [0, 120_000, 90_000.5]:
        assert client.post(
            path, headers=owner, json={**body, "price_vnd": price}
        ).status_code in [409, 422]
    created = client.post(path, headers=owner, json=body)
    assert created.status_code == 201 and created.json()["status"] == "SCHEDULED"
    offer_id = created.json()["id"]
    assert client.post(path, headers=owner, json=body).status_code == 409
    before = snapshot(database_engine, Court, Slot, SlotOffer, Booking, SlotClaim)
    assert (
        client.post(
            f"/api/owner/offers/{offer_id}/cancel", headers=other_owner
        ).status_code
        == 403
    )
    assert (
        snapshot(database_engine, Court, Slot, SlotOffer, Booking, SlotClaim) == before
    )
    # Pending cancellation rechecks the threshold, and returns the current ACTIVE state.
    app.dependency_overrides[get_clock] = lambda: (
        lambda session: START - timedelta(hours=3)
    )
    changed = client.post(f"/api/owner/offers/{offer_id}/cancel", headers=owner)
    assert changed.status_code == 409
    assert changed.json()["detail"]["offer"]["status"] == "ACTIVE"
    rows = client.get(path, headers=owner).json()
    assert rows[0]["status"] == "ACTIVE" and rows[0]["eligible"]
    public = client.get(f"/api/courts/{court}/preview").json()["slots"][0]
    assert public["price_vnd"] == 90_000 and public["regular_price_vnd"] == 120_000
    assert (
        client.post(f"/api/owner/offers/{offer_id}/deactivate", headers=owner).json()[
            "status"
        ]
        == "DEACTIVATED"
    )
    assert (
        client.get(f"/api/courts/{court}/preview").json()["slots"][0]["price_vnd"]
        == 120_000
    )


def test_tc057_manual_offer_rejections_and_new_configuration_are_atomic(
    committed_api, database_engine
):
    client, actor = committed_api
    owner, other, player = [actor(role) for role in ("owner", "owner", "player")]
    court_id = create_court(client, owner)
    available, blocked, booked = publish(client, owner, court_id, 3).json()
    assert (
        client.patch(
            f"/api/owner/slots/{blocked['id']}", headers=owner, json={"blocked": True}
        ).status_code
        == 200
    )
    selected = {"slot_ids": [booked["id"]]}
    quote = client.post("/api/bookings/review", headers=player, json=selected).json()[
        "quote"
    ]
    assert (
        client.post(
            "/api/bookings", headers=player, json={**selected, "quote": quote}
        ).status_code
        == 201
    )
    protected = (Court, Slot, SlotOffer, Booking, BookingSlot, SlotClaim)
    before = snapshot(database_engine, *protected)
    path = f"/api/owner/slots/{available['id']}/offers"
    body = {"mode": "manual", "price_vnd": 90_000}
    moment = START - timedelta(hours=3)
    app.dependency_overrides[get_clock] = lambda: lambda _: moment
    for headers, expected in (({}, 401), (other, 403), (player, 403)):
        assert client.post(path, headers=headers, json=body).status_code == expected
        assert snapshot(database_engine, *protected) == before
    for price in (0, -1, 85_000.5, 120_000, 130_000):
        result = client.post(path, headers=owner, json={**body, "price_vnd": price})
        assert result.status_code == 422
        assert snapshot(database_engine, *protected) == before
    for slot in (blocked, booked):
        result = client.post(
            f"/api/owner/slots/{slot['id']}/offers", headers=owner, json=body
        )
        assert (
            result.status_code == 409
            and result.json()["detail"]["code"] == "SLOT_UNAVAILABLE"
        )
        assert snapshot(database_engine, *protected) == before
    for check_at, code in (
        (START - timedelta(hours=24, microseconds=1), "MANUAL_WINDOW"),
        (START, "SLOT_UNAVAILABLE"),
    ):
        moment = check_at
        result = client.post(path, headers=owner, json=body)
        assert result.status_code == 409 and result.json()["detail"]["code"] == code
        assert snapshot(database_engine, *protected) == before
    moment = START - timedelta(hours=24)
    created = client.post(path, headers=owner, json=body)
    assert created.status_code == 201 and created.json()["status"] == "ACTIVE"
    after = snapshot(database_engine, *protected)
    duplicate = client.post(path, headers=owner, json=body)
    assert (
        duplicate.status_code == 409
        and duplicate.json()["detail"]["code"] == "OFFER_EXISTS"
    )
    assert snapshot(database_engine, *protected) == after


def test_owner_legacy_registration_email_recovers_without_optional_profile(
    committed_api, database_engine, monkeypatch
):
    from types import SimpleNamespace

    from app.core import auth
    from app.db.models import User

    client, actor = committed_api
    owner, player = actor("owner"), actor("player")
    court = create_court(client, owner)
    slot = publish(client, owner, court).json()[0]
    selected = {"slot_ids": [slot["id"]]}
    review = client.post("/api/bookings/review", headers=player, json=selected).json()
    booking = client.post(
        "/api/bookings", headers=player, json={**selected, "quote": review["quote"]}
    ).json()
    with Session(database_engine) as session, session.begin():
        session.get(User, uuid.UUID(booking["player_id"])).registration_email = None
    monkeypatch.setattr(
        auth.auth,
        "get_user",
        lambda *a, **kw: SimpleNamespace(email="legacy-player@courtmate.test"),
    )
    result = client.get(f"/api/owner/bookings/{booking['id']}", headers=owner)
    assert result.status_code == 200
    assert result.json()["player_contact"] == {
        "registration_email": "legacy-player@courtmate.test",
        "display_name": None,
    }
    assert (
        "contact_preferences" not in result.text and "firebase_uid" not in result.text
    )
