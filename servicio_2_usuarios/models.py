"""Tablas de estudiantes.db."""
from datetime import datetime
from typing import Optional

from sqlalchemy import CheckConstraint, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from database import Base


class Estudiante(Base):
    __tablename__ = "estudiantes"

    id: Mapped[int] = mapped_column(primary_key=True)
    nombre: Mapped[str] = mapped_column(String(100))
    email: Mapped[str] = mapped_column(String(150), unique=True)
    activo: Mapped[bool] = mapped_column(default=True)


class Avance(Base):
    __tablename__ = "avances"
    __table_args__ = (CheckConstraint("porcentaje BETWEEN 0 AND 100", name="chk_porcentaje"),)

    # La llave compuesta permite un solo avance por estudiante y curso
    estudiante_id: Mapped[int] = mapped_column(ForeignKey("estudiantes.id"), primary_key=True)
    # Solo guardamos el ID: el curso vive en la base de datos de :8001
    curso_id: Mapped[int] = mapped_column(primary_key=True)
    porcentaje: Mapped[int] = mapped_column(default=0)
    fecha_completado: Mapped[Optional[datetime]]

    @property
    def completado(self) -> bool:
        return self.porcentaje == 100
