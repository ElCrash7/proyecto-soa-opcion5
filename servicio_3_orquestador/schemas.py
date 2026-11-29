"""Esquemas Pydantic (Request / Response) del Orquestador."""
from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

Estado = Literal["PENDIENTE", "CONFIRMADA", "RECHAZADA", "CANCELADA", "REVERSION_PENDIENTE"]


class InscripcionCreate(BaseModel):
    estudiante_id: int = Field(..., gt=0, description="ID del estudiante (servicio :8002).", examples=[1])
    curso_id: int = Field(..., gt=0, description="ID del curso (servicio :8001).", examples=[1])
    metodo_pago: Literal["SIMULAR_APROBADO", "SIMULAR_RECHAZO"] = Field(..., description="Resultado del cobro simulado. El monto se toma del precio del curso.", examples=["SIMULAR_APROBADO"])


class InscripcionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int = Field(..., description="Identificador de la inscripción.", examples=[1])
    referencia: str = Field(..., description="Referencia compartida con la reserva y el pago.", examples=["INS-3f2a9c"])
    estudiante_id: int = Field(..., description="ID del estudiante.", examples=[1])
    curso_id: int = Field(..., description="ID del curso.", examples=[1])
    monto: float = Field(..., description="Precio del curso en MXN.", examples=[299.0])
    estado: Estado = Field(..., description="Estado de la inscripción.", examples=["CONFIRMADA"])
    detalle: Optional[str] = Field(None, description="Motivo, si no se completó.", examples=[None])
    creada_en: datetime = Field(..., description="Fecha de registro (UTC).", examples=["2026-11-29T01:00:00"])


class DetalleError(BaseModel):
    mensaje: str = Field(..., description="Qué ocurrió.", examples=["El pago fue rechazado"])
    referencia: str = Field(..., description="Sirve para consultar la reserva, el pago y la inscripción.", examples=["INS-3f2a9c"])
    estado: Estado = Field(..., description="Estado final de la inscripción.", examples=["RECHAZADA"])


class ErrorInscripcionOut(BaseModel):
    detail: DetalleError = Field(..., description="Detalle del error.")


class SaludOut(BaseModel):
    servicio: str = Field(..., description="Nombre del servicio.", examples=["inscripciones"])
    estado: str = Field(..., description="Estado del servicio.", examples=["ok"])
