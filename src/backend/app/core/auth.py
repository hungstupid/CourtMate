import json
import os
from threading import Lock
from typing import Annotated, Any
from uuid import UUID

import firebase_admin
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from firebase_admin import auth, credentials
from google.auth.credentials import AnonymousCredentials
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.settings import get_settings
from app.db.models import User
from app.db.session import get_session

bearer = HTTPBearer(auto_error=False)
FIREBASE_APP_NAME = "courtmate"
_app_lock = Lock()


class EmulatorCredential(credentials.Base):
    def get_credential(self) -> AnonymousCredentials:
        return AnonymousCredentials()


def firebase_app() -> firebase_admin.App:
    settings = get_settings()
    with _app_lock:
        if settings.app_env == "production" and os.getenv(
            "FIREBASE_AUTH_EMULATOR_HOST"
        ):
            raise RuntimeError("Firebase Auth Emulator is forbidden in production.")
        try:
            return firebase_admin.get_app(FIREBASE_APP_NAME)
        except ValueError:
            pass
        if settings.firebase_auth_emulator_host:
            # The Admin SDK reads this setting from os.environ.
            os.environ["FIREBASE_AUTH_EMULATOR_HOST"] = (
                settings.firebase_auth_emulator_host
            )
            credential = EmulatorCredential()
        else:
            raw = settings.firebase_service_account_json.get_secret_value()
            credential = (
                credentials.Certificate(json.loads(raw))
                if raw
                else credentials.ApplicationDefault()
            )
        return firebase_admin.initialize_app(
            credential,
            {"projectId": settings.firebase_project_id},
            name=FIREBASE_APP_NAME,
        )


def verified_identity(
    authorization: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> dict[str, Any]:
    if not authorization:
        raise HTTPException(
            401,
            "A Firebase ID token is required.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        app = firebase_app()
    except Exception as error:
        raise HTTPException(
            503, "Identity initialization is temporarily unavailable."
        ) from error
    try:
        return auth.verify_id_token(
            authorization.credentials, app=app, check_revoked=True
        )
    except (
        ValueError,
        auth.InvalidIdTokenError,
        auth.UserDisabledError,
        auth.UserNotFoundError,
    ) as error:
        raise HTTPException(
            401,
            "Invalid, expired, revoked, disabled or deleted Firebase identity.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from error
    except Exception as error:
        # Fail closed during a Firebase outage, without logging credentials or tokens.
        raise HTTPException(
            503, "Identity verification is temporarily unavailable."
        ) from error


def registered_user(
    identity: Annotated[dict[str, Any], Depends(verified_identity)],
    session: Annotated[Session, Depends(get_session, scope="function")],
) -> User:
    uid = identity.get("uid")
    if not isinstance(uid, str) or not uid or len(uid) > 128:
        raise HTTPException(401, "Invalid Firebase identity.")
    user = session.scalar(select(User).where(User.firebase_uid == uid))
    if user is None or user.role not in {"player", "owner"}:
        raise HTTPException(
            403,
            {
                "code": "ACCOUNT_UNREGISTERED",
                "message": "Complete initial account registration before continuing.",
            },
        )
    return user


def current_user(
    identity: Annotated[dict[str, Any], Depends(verified_identity)],
    user: Annotated[User, Depends(registered_user)],
) -> User:
    # Email belongs to Firebase; request bodies/profile edits cannot overwrite it.
    email = identity.get("email")
    if isinstance(email, str) and len(email) <= 320:
        user.registration_email = email
    return user


def require_player_readonly(user: Annotated[User, Depends(registered_user)]) -> User:
    # Join can commit a closure while rejecting the mutation. Identity lookup
    # here must not sync profile fields in the same transaction.
    return require_player(user)


def require_owner(user: Annotated[User, Depends(current_user)]) -> User:
    if user.role != "owner":
        raise HTTPException(403, "Court Owner access is required.")
    return user


def require_player(user: Annotated[User, Depends(current_user)]) -> User:
    if user.role != "player":
        raise HTTPException(403, "Player access is required.")
    return user


def require_resource_ownership(user: User, owner_id: UUID) -> None:
    """Use with require_owner on future Owner-managed resource mutations."""
    if user.role != "owner" or user.id != owner_id:
        raise HTTPException(403, "This resource belongs to another Court Owner.")


def registration_email(user: User) -> str | None:
    """Backfill legacy accounts only from the trusted identity provider."""
    if user.registration_email is None:
        try:
            record = auth.get_user(user.firebase_uid, app=firebase_app())
            if isinstance(record.email, str) and len(record.email) <= 320:
                user.registration_email = record.email
        except Exception:
            # An external outage must not hide the Owner's otherwise valid booking.
            # No contact is fabricated and no provider response/credential is exposed.
            pass
    return user.registration_email
