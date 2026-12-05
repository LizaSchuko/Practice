import os

from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import URL, create_engine
from sqlalchemy.orm import Session


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def get_database_url():
    load_dotenv(PROJECT_ROOT / ".env")

    return URL.create(
        drivername="postgresql+psycopg",
        username=os.environ["DB_USER"],
        password=os.environ["DB_PASSWORD"],
        host=os.getenv("DB_HOST", "127.0.0.1"),
        port=int(os.getenv("DB_PORT", "5432")),
        database=os.environ["DB_NAME"]
    )


@lru_cache(maxsize=1)
def get_engine():
    return create_engine(
        get_database_url(),
        pool_pre_ping=True
    )


def get_session():
    return Session(get_engine())