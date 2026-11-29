"""Tablas de inscripciones.db."""
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import Index, String, text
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
