"""Esquemas Pydantic del servicio de Notificaciones."""
from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator


# ---------- Mensaje que llega por RabbitMQ ----------

class DatosEstudiante(BaseModel):
    id: int = Field(..., gt=0)
    nombre: str = Field(..., min_length=1, max_length=100)
    email: str = Field(..., min_length=3, max_length=150, pattern=r"^[^@\s]+@[^@\s]+$")


class DatosCurso(BaseModel):
    id: int = Field(..., gt=0)
    titulo: str = Field(..., min_length=1, max_length=150)


class DatosCertificado(BaseModel):
    codigo: str = Field(..., min_length=1)
    url: str = Field(..., pattern=r"^https?://")


class DatosEvento(BaseModel):
    referencia: str = Field(..., min_length=1, max_length=64)
    estudiante: DatosEstudiante
    curso: DatosCurso
    certificado: Optional[DatosCertificado] = None


class Evento(BaseModel):
    evento_id: str = Field(..., min_length=1, max_length=64)
    tipo: Literal["inscripcion.confirmada", "curso.completado", "certificado.generado"]
    datos: DatosEvento
    simular_fallo: bool = False

    @model_validator(mode="after")
    def exigir_certificado(self):
        if self.tipo == "certificado.generado" and self.datos.certificado is None:
            raise ValueError("certificado.generado necesita los datos del certificado")
        return self


# ---------- API ----------

class NotificacionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    evento_id: str = Field(..., description="Evento que originó el correo.", examples=["7b0c2f4e-1d7a-4c43-9a55-0f6f2b8a9c11"])
    tipo: str = Field(..., description="Routing key del evento.", examples=["certificado.generado"])
    referencia: str = Field(..., description="Inscripción.", examples=["INS-3f2a9c"])
    destinatario: str = Field(..., description="Correo del estudiante.", examples=["carlos.ramirez@example.com"])
    asunto: str = Field(..., description="Asunto del correo.", examples=["Tu certificado está listo"])
    enlace: Optional[str] = Field(None, description="Enlace al diploma, si aplica.", examples=["http://localhost:8005/certificados/abc/pdf"])
    estado: Literal["ENVIADO", "SIMULADO"] = Field(..., description="ENVIADO: Resend aceptó el correo. SIMULADO: no se envió.", examples=["SIMULADO"])
    proveedor_id: Optional[str] = Field(None, description="ID que devuelve Resend.", examples=[None])
    creado_en: datetime = Field(..., description="Fecha de registro (UTC).", examples=["2026-11-29T03:00:00"])


class RegistroOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    worker: str = Field(..., description="Consumidor que actuó.", examples=["notificador-1"])
    accion: str = Field(..., description="PROCESADO, DUPLICADO, REINTENTO o ENVIADO_DLQ.", examples=["PROCESADO"])
    evento_id: Optional[str] = Field(None, description="ID del evento.", examples=["7b0c2f4e-1d7a-4c43-9a55-0f6f2b8a9c11"])
    intento: int = Field(..., description="Número de intento.", examples=[1])
    detalle: str = Field(..., description="Descripción.", examples=["Correo SIMULADO"])
    fecha: datetime = Field(..., description="Fecha (UTC).", examples=["2026-11-29T03:00:00"])


class EstadoOut(BaseModel):
    modo_correo: Literal["simulado", "real"] = Field(..., description="Modo configurado en .env.", examples=["simulado"])
    consumidor_conectado: bool = Field(..., description="True si está escuchando la cola.", examples=[True])


class FalloCreate(BaseModel):
    tipo: Literal["EXCEPCION_SIMULADA", "PAYLOAD_INVALIDO"] = Field(..., description="Clase de fallo a provocar.", examples=["EXCEPCION_SIMULADA"])


class FalloOut(BaseModel):
    mensaje: str = Field(..., description="Confirmación.", examples=["Mensaje de prueba enviado a notificaciones_queue"])
    evento_id: str = Field(..., description="Úsalo para buscar en /logs.", examples=["FALLO-3f2a9c"])


class SaludOut(BaseModel):
    servicio: str = Field(..., description="Nombre del servicio.", examples=["notificaciones"])
    estado: str = Field(..., description="Estado del servicio.", examples=["ok"])
