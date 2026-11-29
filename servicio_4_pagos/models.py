"""Tablas de pagos.db."""
from datetime import datetime, timezone

from sqlalchemy import CheckConstraint, Index, String, text
from sqlalchemy.orm import Mapped, mapped_column

from database import Base


def ahora() -> datetime:
    return datetime.now(timezone.utc)


class Pago(Base):
    __tablename__ = "pagos"
    __table_args__ = (
        CheckConstraint("monto_centavos > 0", name="chk_monto"),
        # Evita cobrar dos veces el mismo curso al mismo estudiante
        Index(
            "uq_pago_aprobado",
            "estudiante_id",
            "curso_id",
            unique=True,
            sqlite_where=text("estado = 'APROBADO'"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    # La genera el orquestador: la misma referencia nunca produce dos cobros
    referencia: Mapped[str] = mapped_column(String(64), unique=True)
    # Solo IDs: estudiantes y cursos viven en las bases de otros servicios
    estudiante_id: Mapped[int]
    curso_id: Mapped[int]
    monto_centavos: Mapped[int]
    metodo_pago: Mapped[str] = mapped_column(String(20))
    estado: Mapped[str] = mapped_column(String(12))  # APROBADO, RECHAZADO o REEMBOLSADO
    creado_en: Mapped[datetime] = mapped_column(default=ahora)

    @property
    def monto(self) -> float:
        return self.monto_centavos / 100
