from typing import Optional
from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker
from app.config import DATABASE_URL, DB_SSL_CA, build_mysql_ssl_context


def get_engine_kwargs(database_url: str, ssl_ca: Optional[str] = None) -> dict:
    if database_url.startswith("sqlite"):
        return {"connect_args": {"check_same_thread": False}}
    if database_url.startswith("mysql"):
        return {
            "connect_args": {"ssl": build_mysql_ssl_context(ssl_ca)},
            "pool_pre_ping": True,
            "pool_recycle": 280,
            "pool_size": 5,
            "max_overflow": 5,
        }
    return {}


engine = create_engine(DATABASE_URL, **get_engine_kwargs(DATABASE_URL, DB_SSL_CA))

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

Base = declarative_base()

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
