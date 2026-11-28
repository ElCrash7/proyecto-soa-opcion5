"""Tablas de cursos.db."""
from datetime import datetime, timezone

from sqlalchemy import CheckConstraint, ForeignKey, Index, String, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database import Base


def ahora() -> datetime:
    return datetime.now(timezone.utc)


class Instructor(Base):
    __tablename__ = "instructores"

    id: Mapped[int] = mapped_column(primary_key=True)
    nombre: Mapped[str] = mapped_column(String(100))
    email: Mapped[str] = mapped_column(String(150), unique=True)


class Curso(Base):
    __tablename__ = "cursos"
    __table_args__ = (
        CheckConstraint("precio_centavos > 0", name="chk_precio"),
        CheckConstraint("cupo_maximo > 0", name="chk_cupo"),
        CheckConstraint(
            "lugares_ocupados >= 0 AND lugares_ocupados <= cupo_maximo",
            name="chk_ocupados",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    titulo: Mapped[str] = mapped_column(String(150))
    descripcion: Mapped[str] = mapped_column(String(500))
    # El dinero se guarda en centavos (entero) para evitar errores de redondeo
    precio_centavos: Mapped[int]
    cupo_maximo: Mapped[int]
    lugares_ocupados: Mapped[int] = mapped_column(default=0)
    activo: Mapped[bool] = mapped_column(default=True)
    instructor_id: Mapped[int] = mapped_column(ForeignKey("instructores.id"))

    instructor: Mapped[Instructor] = relationship()
    temas: Mapped[list["Tema"]] = relationship(
        cascade="all, delete-orphan", order_by="Tema.id"
    )

    @property
    def precio(self) -> float:
        return self.precio_centavos / 100

    @property
    def lugares_disponibles(self) -> int:
        return self.cupo_maximo - self.lugares_ocupados

    @property
    def estado(self) -> str:
        if not self.activo:
            return "INACTIVO"
        return "DISPONIBLE" if self.lugares_disponibles > 0 else "AGOTADO"

    @property
    def duracion_horas(self) -> int:
        return sum(tema.horas for tema in self.temas)


class Tema(Base):
    __tablename__ = "temas"
    __table_args__ = (CheckConstraint("horas > 0", name="chk_horas"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    curso_id: Mapped[int] = mapped_column(ForeignKey("cursos.id"))
    titulo: Mapped[str] = mapped_column(String(150))
    horas: Mapped[int]


class Reserva(Base):
    """Un lugar apartado en un curso. Es lo que el orquestador libera en un rollback."""

    __tablename__ = "reservas"
    __table_args__ = (
        # Un alumno no puede tener dos reservas vigentes del mismo curso
        Index(
            "uq_reserva_vigente",
            "curso_id",
            "estudiante_id",
            unique=True,
            sqlite_where=text("estado != 'LIBERADA'"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    # Identificador que genera el orquestador; permite reintentar sin duplicar
    referencia: Mapped[str] = mapped_column(String(64), unique=True)
    curso_id: Mapped[int] = mapped_column(ForeignKey("cursos.id"))
    # Solo guardamos el ID: el estudiante vive en la base de datos de :8002
    estudiante_id: Mapped[int]
    estado: Mapped[str] = mapped_column(String(12), default="BLOQUEADA")
    creada_en: Mapped[datetime] = mapped_column(default=ahora)
    actualizada_en: Mapped[datetime] = mapped_column(default=ahora, onupdate=ahora)
