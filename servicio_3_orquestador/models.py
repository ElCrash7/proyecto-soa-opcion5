"""Tablas de inscripciones.db."""
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import Index, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from database import Base


def ahora() -> datetime:
    return datetime.now(timezone.utc)


class Inscripcion(Base):
    __tablename__ = "inscripciones"
    __table_args__ = (
        # Una sola inscripción vigente o en proceso por estudiante y curso
        Index(
            "uq_inscripcion_vigente",
            "estudiante_id",
            "curso_id",
            unique=True,
            sqlite_where=text("estado IN ('PENDIENTE', 'CONFIRMADA', 'REVERSION_PENDIENTE')"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    referencia: Mapped[str] = mapped_column(String(64), unique=True)
    estudiante_id: Mapped[int]
    curso_id: Mapped[int]
    monto_centavos: Mapped[int]
    estado: Mapped[str] = mapped_column(String(24), default="PENDIENTE")
    detalle: Mapped[Optional[str]] = mapped_column(String(250))
    creada_en: Mapped[datetime] = mapped_column(default=ahora)

    @property
    def monto(self) -> float:
        return self.monto_centavos / 100


class EventoPendiente(Base):
    """Eventos por publicar (o ya publicados) en RabbitMQ."""

    __tablename__ = "eventos"
    # Un solo evento de cada tipo por inscripción
    __table_args__ = (UniqueConstraint("referencia", "tipo", name="uq_evento"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    evento_id: Mapped[str] = mapped_column(String(36), unique=True)
    tipo: Mapped[str] = mapped_column(String(40))
    referencia: Mapped[str] = mapped_column(String(64))
    contenido: Mapped[str] = mapped_column(Text)
    creado_en: Mapped[datetime] = mapped_column(default=ahora)
    publicado_en: Mapped[Optional[datetime]]
    ultimo_error: Mapped[Optional[str]] = mapped_column(String(250))

    @property
    def publicado(self) -> bool:
        return self.publicado_en is not None
