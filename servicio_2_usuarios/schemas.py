"""Esquemas Pydantic (Request / Response) del servicio de Estudiantes."""
from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class EstudianteCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    nombre: str = Field(..., min_length=3, max_length=100, description="Nombre completo del estudiante.", examples=["Carlos Ramírez"])
    email: EmailStr = Field(..., description="Correo electrónico. Debe ser único.", examples=["carlos.ramirez@example.com"])


class EstudianteUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    nombre: Optional[str] = Field(None, min_length=3, max_length=100, description="Nuevo nombre (opcional).", examples=["Carlos Ramírez Soto"])
    email: Optional[EmailStr] = Field(None, description="Nuevo correo (opcional). Debe seguir siendo único.", examples=["carlos.soto@example.com"])


class EstudianteOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int = Field(..., description="Identificador del estudiante.", examples=[1])
    nombre: str = Field(..., description="Nombre completo.", examples=["Carlos Ramírez"])
    email: str = Field(..., description="Correo electrónico.", examples=["carlos.ramirez@example.com"])
    activo: bool = Field(..., description="False si el estudiante fue inactivado.", examples=[True])


class AvanceUpdate(BaseModel):
    porcentaje: int = Field(..., ge=0, le=100, description="Porcentaje del curso completado.", examples=[100])


class AvanceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    estudiante_id: int = Field(..., description="ID del estudiante.", examples=[1])
    curso_id: int = Field(..., description="ID del curso (servicio :8001).", examples=[1])
    porcentaje: int = Field(..., description="Porcentaje completado.", examples=[100])
    completado: bool = Field(..., description="True cuando el avance llega a 100.", examples=[True])
    fecha_completado: Optional[datetime] = Field(None, description="Fecha (UTC) en que se completó.", examples=["2026-11-28T22:00:00"])


class SaludOut(BaseModel):
    servicio: str = Field(..., description="Nombre del servicio.", examples=["estudiantes"])
    estado: str = Field(..., description="Estado del servicio.", examples=["ok"])
