"""Tablas de certificados.db."""
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import LargeBinary, String
from sqlalchemy.orm import Mapped, mapped_column

from database import Base


def ahora() -> datetime:
    return datetime.now(timezone.utc)


class Certificado(Base):
    __tablename__ = "certificados"

    id: Mapped[int] = mapped_column(primary_key=True)
    # Código difícil de adivinar: forma parte del enlace del certificado
    codigo: Mapped[str] = mapped_column(String(32), unique=True)
    # Un solo certificado por inscripción, aunque el evento llegue repetido
    referencia: Mapped[str] = mapped_column(String(64), unique=True)
    estudiante_id: Mapped[int]
    estudiante_nombre: Mapped[str] = mapped_column(String(100))
    estudiante_email: Mapped[str] = mapped_column(String(150))
    curso_id: Mapped[int]
    curso_titulo: Mapped[str] = mapped_column(String(150))
    duracion_horas: Mapped[int]
    instructor: Mapped[str] = mapped_column(String(100))
    insignia: Mapped[str] = mapped_column(String(180))
    fecha_emision: Mapped[str] = mapped_column(String(10))
    firma: Mapped[str] = mapped_column(String(64))
    pdf: Mapped[bytes] = mapped_column(LargeBinary)
    worker: Mapped[str] = mapped_column(String(20))
    # True cuando RabbitMQ confirmó el evento certificado.generado
    evento_publicado: Mapped[bool] = mapped_column(default=False)
    creado_en: Mapped[datetime] = mapped_column(default=ahora)


class Registro(Base):
    """Bitácora de lo que hace cada worker."""

    __tablename__ = "registros"

    id: Mapped[int] = mapped_column(primary_key=True)
    worker: Mapped[str] = mapped_column(String(20))
    accion: Mapped[str] = mapped_column(String(20))  # PROCESADO, DUPLICADO, REINTENTO o ENVIADO_DLQ
    evento_id: Mapped[Optional[str]] = mapped_column(String(64))
    referencia: Mapped[Optional[str]] = mapped_column(String(64))
    intento: Mapped[int]
    detalle: Mapped[str] = mapped_column(String(250))
    fecha: Mapped[datetime] = mapped_column(default=ahora)
