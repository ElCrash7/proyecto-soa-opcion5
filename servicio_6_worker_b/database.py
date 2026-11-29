"""Conexión a la base de datos propia del servicio de Notificaciones (notificaciones.db)."""
from pathlib import Path

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, sessionmaker

# La ruta se calcula desde este archivo: notificaciones.db siempre queda en esta carpeta
RUTA_DB = Path(__file__).resolve().parent / "notificaciones.db"

engine = create_engine(
    f"sqlite:///{RUTA_DB}",
    connect_args={"check_same_thread": False, "timeout": 15},
)


@event.listens_for(engine, "connect")
def activar_llaves_foraneas(conexion, _registro):
    cursor = conexion.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def get_db():
    """Entrega una sesión por petición y la cierra al terminar."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
