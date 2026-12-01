"""Conexión agnóstica a bases SQL (SQLAlchemy) y hojas Excel/CSV."""

from __future__ import annotations

import unicodedata
from collections.abc import Generator

from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker

from .config import Settings, get_settings


def normalize_text(value: str | None) -> str:
    """Normaliza texto a minúsculas sin acentos para búsquedas tolerantes."""
    if value is None:
        return ""
    decomposed = unicodedata.normalize("NFD", str(value))
    stripped = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    return stripped.lower().strip()


def build_engine(database_url: str | None = None) -> Engine:
    """Crea un Engine SQLAlchemy con soporte multi-motor y helper SQLite."""
    settings = get_settings()
    url = database_url or settings.database_url
    connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}

    engine = create_engine(
        url,
        pool_pre_ping=True,
        connect_args=connect_args,
    )

    if url.startswith("sqlite"):
        @event.listens_for(engine, "connect")
        def _register_sqlite_functions(dbapi_connection, _connection_record) -> None:
            dbapi_connection.create_function("NORM_TEXT", 1, normalize_text)

    return engine


_cached_engine: Engine | None = None
_cached_session_factory: sessionmaker | None = None


def _get_session_factory(settings: Settings) -> sessionmaker:
    global _cached_engine, _cached_session_factory
    if _cached_session_factory is None:
        _cached_engine = build_engine(settings.database_url)
        _cached_session_factory = sessionmaker(autocommit=False, autoflush=False, bind=_cached_engine)
    return _cached_session_factory


def get_db() -> Generator[Session | None, None, None]:
    """Dependencia FastAPI: abre sesión SQL o devuelve None si el origen es Excel/CSV."""
    settings = get_settings()
    if settings.is_spreadsheet_source():
        yield None
        return

    factory = _get_session_factory(settings)
    db = factory()
    try:
        yield db
    finally:
        db.close()


def check_data_source_health(settings: Settings, db: Session | None) -> tuple[bool, str | None]:
    """Verifica conectividad con la base de datos SQL o existencia del archivo Excel/CSV."""
    if settings.is_spreadsheet_source():
        file_path = settings.resolve_spreadsheet_path()
        if not file_path.exists():
            return False, f"No se encontró el archivo de datos: {file_path}"
        return True, None

    if db is None:
        return False, "No se pudo inicializar la sesión de base de datos."
    try:
        db.execute(text("SELECT 1"))
        return True, None
    except Exception as exc:  # noqa: BLE001
        return False, str(exc)
