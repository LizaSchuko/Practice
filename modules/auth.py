
import re

from argon2 import PasswordHasher
from argon2.exceptions import (
    VerificationError,
    InvalidHashError
)
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from modules.database import get_session
from modules.models import User


password_hasher = PasswordHasher()

dummy_hash = password_hasher.hash(
    "unused-placeholder-password"
)


def normalize_username(username):
    return username.strip().lower()


def validate_credentials(username, password):
    if not re.fullmatch(r"[a-z0-9_]{3,32}", username):
        raise ValueError(
            "Username must contain 3–32 letters, "
            "digits or underscores."
        )

    if not 12 <= len(password) <= 128:
        raise ValueError(
            "Password must contain 12–128 characters."
        )


def register_user(username, password):
    username = normalize_username(username)

    validate_credentials(username, password)

    password_hash = password_hasher.hash(password)

    statement = (
        insert(User)
        .values(
            username=username,
            password_hash=password_hash
        )
        .on_conflict_do_nothing(
            index_elements=[User.username]
        )
        .returning(User.id)
    )

    with get_session() as session:
        user_id = session.scalar(statement)

        if user_id is None:
            raise ValueError(
                "This username is already taken."
            )

        session.commit()

        return user_id


def authenticate_user(username, password):
    username = normalize_username(username)

    if not password or len(password) > 128:
        return None

    with get_session() as session:
        statement = select(User).where(
            User.username == username
        )

        user = session.scalar(statement)

        stored_hash = (
            user.password_hash
            if user is not None
            else dummy_hash
        )

        try:
            password_hasher.verify(
                stored_hash,
                password
            )

        except (VerificationError, InvalidHashError):
            return None

        if user is None:
            return None

        if password_hasher.check_needs_rehash(
            user.password_hash
        ):
            user.password_hash = password_hasher.hash(
                password
            )

        result = {
            "id": user.id,
            "username": user.username,
            "created_at": user.created_at
        }

        session.commit()

        return result
