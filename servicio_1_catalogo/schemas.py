"""Esquemas Pydantic (Request / Response) del servicio de Cursos."""
from decimal import Decimal
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class Entrada(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)


class InstructorCreate(Entrada):
    nombre: str = Field(..., min_length=3, max_length=100, description="Nombre completo del instructor.", examples=["Ana Torres"])
    email: EmailStr = Field(..., description="Correo único del instructor.", examples=["ana.torres@example.com"])


class InstructorOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int = Field(..., description="Identificador del instructor.", examples=[1])
    nombre: str = Field(..., description="Nombre completo.", examples=["Ana Torres"])
    email: str = Field(..., description="Correo del instructor.", examples=["ana.torres@example.com"])


class TemaCreate(Entrada):
    titulo: str = Field(..., min_length=3, max_length=150, description="Nombre del tema.", examples=["Introducción a FastAPI"])
    horas: int = Field(..., gt=0, le=100, description="Duración del tema en horas.", examples=[4])


class TemaOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int = Field(..., description="Identificador del tema.", examples=[1])
    titulo: str = Field(..., description="Nombre del tema.", examples=["Introducción a FastAPI"])
    horas: int = Field(..., description="Duración en horas.", examples=[4])


class CursoCreate(Entrada):
    titulo: str = Field(..., min_length=3, max_length=150, description="Título del curso.", examples=["Microservicios con Python"])
    descripcion: str = Field(..., min_length=10, max_length=500, description="Resumen del curso.", examples=["Aprende arquitectura SOA con FastAPI y RabbitMQ."])
    precio: Decimal = Field(..., gt=0, max_digits=8, decimal_places=2, description="Precio en pesos mexicanos (MXN).", examples=[499.00])
    cupo_maximo: int = Field(..., gt=0, le=500, description="Número máximo de lugares.", examples=[30])
    instructor_id: int = Field(..., gt=0, description="ID de un instructor registrado.", examples=[1])
    temas: list[TemaCreate] = Field(..., min_length=1, description="Temario del curso (al menos un tema).")


class CursoUpdate(Entrada):
    titulo: Optional[str] = Field(None, min_length=3, max_length=150, description="Nuevo título (opcional).", examples=["Microservicios avanzados"])
    descripcion: Optional[str] = Field(None, min_length=10, max_length=500, description="Nueva descripción (opcional).", examples=["Versión actualizada del curso de SOA."])
    precio: Optional[Decimal] = Field(None, gt=0, max_digits=8, decimal_places=2, description="Nuevo precio en MXN (opcional).", examples=[599.00])
    cupo_maximo: Optional[int] = Field(None, gt=0, le=500, description="Nuevo cupo (opcional). No puede ser menor a los lugares ocupados.", examples=[40])

    model_config = ConfigDict(
        str_strip_whitespace=True,
        json_schema_extra={"example": {"precio": 599.00, "cupo_maximo": 40}},
    )


class CursoOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int = Field(..., description="Identificador del curso.", examples=[1])
    titulo: str = Field(..., description="Título del curso.", examples=["Microservicios con Python"])
    descripcion: str = Field(..., description="Resumen del curso.", examples=["Aprende arquitectura SOA con FastAPI y RabbitMQ."])
    precio: float = Field(..., description="Precio en MXN.", examples=[499.0])
    cupo_maximo: int = Field(..., description="Lugares totales.", examples=[30])
    lugares_ocupados: int = Field(..., description="Lugares bloqueados o confirmados.", examples=[0])
    lugares_disponibles: int = Field(..., description="Lugares libres.", examples=[30])
    estado: Literal["DISPONIBLE", "AGOTADO", "INACTIVO"] = Field(..., description="Estado calculado del curso.", examples=["DISPONIBLE"])
    duracion_horas: int = Field(..., description="Suma de las horas del temario.", examples=[12])
    instructor: InstructorOut = Field(..., description="Instructor que imparte el curso.")
    temas: list[TemaOut] = Field(..., description="Temario del curso.")


class ReservaCreate(Entrada):
    referencia: str = Field(..., min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$", description="Identificador único generado por el orquestador. Repetirlo no ocupa otro lugar.", examples=["INS-demo-0001"])
    estudiante_id: int = Field(..., gt=0, description="ID del estudiante (validado por el orquestador contra :8002).", examples=[1])


class ReservaOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int = Field(..., description="Identificador de la reserva.", examples=[1])
    referencia: str = Field(..., description="Identificador enviado por el orquestador.", examples=["INS-demo-0001"])
    curso_id: int = Field(..., description="Curso reservado.", examples=[3])
    estudiante_id: int = Field(..., description="Estudiante que reservó.", examples=[1])
    estado: Literal["BLOQUEADA", "CONFIRMADA", "LIBERADA"] = Field(..., description="BLOQUEADA (pago pendiente), CONFIRMADA (pagada) o LIBERADA (rollback).", examples=["BLOQUEADA"])


class SaludOut(BaseModel):
    servicio: str = Field(..., description="Nombre del servicio.", examples=["cursos"])
    estado: str = Field(..., description="Estado del servicio.", examples=["ok"])
