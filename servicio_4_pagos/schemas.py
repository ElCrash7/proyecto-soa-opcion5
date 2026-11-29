"""Esquemas Pydantic (Request / Response) del servicio de Pagos."""
from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

MetodoPago = Literal["SIMULAR_APROBADO", "SIMULAR_RECHAZO"]


class PagoCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    referencia: str = Field(..., min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$", description="Identificador único de la operación. Repetirlo no genera otro cobro.", examples=["INS-demo-0001"])
    estudiante_id: int = Field(..., gt=0, description="ID del estudiante (servicio :8002).", examples=[1])
    curso_id: int = Field(..., gt=0, description="ID del curso (servicio :8001).", examples=[1])
    monto: Decimal = Field(..., gt=0, max_digits=8, decimal_places=2, description="Importe en MXN. El orquestador lo toma del precio del curso.", examples=[299.00])
    metodo_pago: MetodoPago = Field(..., description="Pasarela simulada: elige si el cobro se aprueba o se rechaza. No se usan datos de tarjetas.", examples=["SIMULAR_APROBADO"])


class PagoOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int = Field(..., description="Identificador del pago.", examples=[1])
    referencia: str = Field(..., description="Identificador de la operación.", examples=["INS-demo-0001"])
    estudiante_id: int = Field(..., description="ID del estudiante.", examples=[1])
    curso_id: int = Field(..., description="ID del curso.", examples=[1])
    monto: float = Field(..., description="Importe en MXN.", examples=[299.0])
    metodo_pago: MetodoPago = Field(..., description="Opción de simulación usada.", examples=["SIMULAR_APROBADO"])
    estado: Literal["APROBADO", "RECHAZADO", "REEMBOLSADO"] = Field(..., description="Resultado del pago.", examples=["APROBADO"])
    creado_en: datetime = Field(..., description="Fecha de registro (UTC).", examples=["2026-11-29T00:00:00"])


class SaludOut(BaseModel):
    servicio: str = Field(..., description="Nombre del servicio.", examples=["pagos"])
    estado: str = Field(..., description="Estado del servicio.", examples=["ok"])
