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


class EventoOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    evento_id: str = Field(..., description="Identificador único del evento.", examples=["7b0c2f4e-1d7a-4c43-9a55-0f6f2b8a9c11"])
    tipo: str = Field(..., description="Routing key del evento.", examples=["curso.completado"])
    referencia: str = Field(..., description="Inscripción que lo originó.", examples=["INS-3f2a9c"])
    publicado: bool = Field(..., description="True cuando RabbitMQ confirmó la recepción.", examples=[True])
    creado_en: datetime = Field(..., description="Fecha de creación (UTC).", examples=["2026-11-29T01:00:00"])
    publicado_en: Optional[datetime] = Field(None, description="Fecha de publicación (UTC).", examples=["2026-11-29T01:00:01"])
    ultimo_error: Optional[str] = Field(None, description="Último error al intentar publicar.", examples=[None])


class SaludOut(BaseModel):
    servicio: str = Field(..., description="Nombre del servicio.", examples=["inscripciones"])
    estado: str = Field(..., description="Estado del servicio.", examples=["ok"])
