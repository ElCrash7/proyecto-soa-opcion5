"""Esquemas Pydantic del servicio de Certificados."""
from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


# ---------- Mensaje que llega por RabbitMQ ----------

class DatosEstudiante(BaseModel):
    id: int = Field(..., gt=0)
    nombre: str = Field(..., min_length=1, max_length=100)
    email: str = Field(..., min_length=3, max_length=150)


class DatosCurso(BaseModel):
    id: int = Field(..., gt=0)
    titulo: str = Field(..., min_length=1, max_length=150)
    duracion_horas: int = Field(..., gt=0)
    instructor: str = Field(..., min_length=1, max_length=100)


class DatosEvento(BaseModel):
    referencia: str = Field(..., min_length=1, max_length=64)
    estudiante: DatosEstudiante
    curso: DatosCurso


class EventoCursoCompletado(BaseModel):
    evento_id: str = Field(..., min_length=1, max_length=64)
    tipo: Literal["curso.completado"]
    datos: DatosEvento
    simular_fallo: bool = False


# ---------- API ----------

class CertificadoOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    codigo: str = Field(..., description="Código único del certificado.", examples=["9f1c2b7a4d5e4f0a8b3c6d2e1f0a9b8c"])
    referencia: str = Field(..., description="Inscripción de origen.", examples=["INS-3f2a9c"])
    estudiante_id: int = Field(..., description="ID del estudiante.", examples=[1])
    estudiante_nombre: str = Field(..., description="Nombre en el diploma.", examples=["Carlos Ramírez"])
    curso_id: int = Field(..., description="ID del curso.", examples=[1])
    curso_titulo: str = Field(..., description="Curso completado.", examples=["Python desde cero"])
    insignia: str = Field(..., description="Insignia digital obtenida.", examples=["Curso completado: Python desde cero"])
    fecha_emision: str = Field(..., description="Fecha de emisión (UTC).", examples=["2026-11-29"])
    firma: str = Field(..., description="Sello digital HMAC-SHA256 de los datos.", examples=["a3f5..."])
    worker: str = Field(..., description="Worker que lo generó.", examples=["worker-1"])
    evento_publicado: bool = Field(..., description="True si ya se publicó certificado.generado.", examples=[True])
    creado_en: datetime = Field(..., description="Fecha de registro (UTC).", examples=["2026-11-29T02:00:00"])


class VerificacionOut(BaseModel):
    valido: bool = Field(..., description="True si los datos registrados coinciden con el sello digital.", examples=[True])
    estudiante_nombre: str = Field(..., description="Nombre del estudiante.", examples=["Carlos Ramírez"])
    curso_titulo: str = Field(..., description="Curso completado.", examples=["Python desde cero"])
    fecha_emision: str = Field(..., description="Fecha de emisión.", examples=["2026-11-29"])


class RegistroOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    worker: str = Field(..., description="Worker que actuó.", examples=["worker-2"])
    accion: str = Field(..., description="PROCESADO, DUPLICADO, REINTENTO o ENVIADO_DLQ.", examples=["PROCESADO"])
    evento_id: Optional[str] = Field(None, description="ID del evento.", examples=["7b0c2f4e-1d7a-4c43-9a55-0f6f2b8a9c11"])
    referencia: Optional[str] = Field(None, description="Inscripción.", examples=["INS-3f2a9c"])
    intento: int = Field(..., description="Número de intento.", examples=[1])
    detalle: str = Field(..., description="Descripción.", examples=["Certificado generado"])
    fecha: datetime = Field(..., description="Fecha (UTC).", examples=["2026-11-29T02:00:00"])


class WorkerOut(BaseModel):
    worker: str = Field(..., description="Nombre del worker.", examples=["worker-1"])
    conectado: bool = Field(..., description="True si está escuchando la cola.", examples=[True])


class FalloCreate(BaseModel):
    tipo: Literal["EXCEPCION_SIMULADA", "PAYLOAD_INVALIDO"] = Field(..., description="Clase de fallo a provocar.", examples=["EXCEPCION_SIMULADA"])


class FalloOut(BaseModel):
    mensaje: str = Field(..., description="Confirmación.", examples=["Mensaje de prueba enviado a certificados_queue"])
    evento_id: str = Field(..., description="Úsalo para buscar en /logs.", examples=["FALLO-3f2a9c"])


class SaludOut(BaseModel):
    servicio: str = Field(..., description="Nombre del servicio.", examples=["certificados"])
    estado: str = Field(..., description="Estado del servicio.", examples=["ok"])
