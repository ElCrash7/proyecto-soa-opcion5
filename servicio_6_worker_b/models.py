"""Tablas de notificaciones.db."""
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column

from database import Base


def ahora() -> datetime:
    return datetime.now(timezone.utc)


class Notificacion(Base):
    __tablename__ = "notificaciones"

    id: Mapped[int] = mapped_column(primary_key=True)
    # Un correo por evento, aunque el mensaje llegue repetido
    evento_id: Mapped[str] = mapped_column(String(64), unique=True)
    tipo: Mapped[str] = mapped_column(String(40))
    referencia: Mapped[str] = mapped_column(String(64))
    destinatario: Mapped[str] = mapped_column(String(150))
    asunto: Mapped[str] = mapped_column(String(250))
    enlace: Mapped[Optional[str]] = mapped_column(String(300))
    estado: Mapped[str] = mapped_column(String(10))  # ENVIADO o SIMULADO
    proveedor_id: Mapped[Optional[str]] = mapped_column(String(80))
    creado_en: Mapped[datetime] = mapped_column(default=ahora)


class Registro(Base):
    """Bitácora del consumidor."""

    __tablename__ = "registros"

    id: Mapped[int] = mapped_column(primary_key=True)
    worker: Mapped[str] = mapped_column(String(20))
    accion: Mapped[str] = mapped_column(String(20))  # PROCESADO, DUPLICADO, REINTENTO o ENVIADO_DLQ
    evento_id: Mapped[Optional[str]] = mapped_column(String(64))
    intento: Mapped[int]
    detalle: Mapped[str] = mapped_column(String(250))
    fecha: Mapped[datetime] = mapped_column(default=ahora)
