"""Servicio de Notificaciones y Diplomas (:8006): API de consulta + consumidor de RabbitMQ."""
import json
import threading
import uuid
from contextlib import asynccontextmanager
from typing import Optional

import pika
from fastapi import Depends, FastAPI, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

import consumer
from database import Base, engine, get_db
from models import Notificacion, Registro
from schemas import EstadoOut, FalloCreate, FalloOut, NotificacionOut, RegistroOut, SaludOut


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
    detener = threading.Event()
    hilo = threading.Thread(target=consumer.ciclo_worker, args=("notificador-1", detener), daemon=True)
    hilo.start()
    yield
    detener.set()
    hilo.join(timeout=15)


app = FastAPI(
    title="Servicio de Notificaciones y Diplomas",
    version="1.0.0",
    description="Envía por correo las confirmaciones y el enlace del certificado. "
                "Consume notificaciones_queue. Base de datos propia: notificaciones.db.",
    openapi_tags=[
        {"name": "Notificaciones", "description": "Historial de correos."},
        {"name": "Consumidor", "description": "Estado y bitácora."},
        {"name": "Pruebas", "description": "Fallos controlados para demostrar la DLQ."},
        {"name": "Salud", "description": "Estado del servicio."},
    ],
    lifespan=lifespan,
)


@app.get("/health", response_model=SaludOut, tags=["Salud"], summary="Verificar el servicio",
         description="Permite comprobar que el servicio está encendido.")
def salud():
    return {"servicio": "notificaciones", "estado": "ok"}


@app.get("/notificaciones", response_model=list[NotificacionOut], tags=["Notificaciones"],
         summary="Listar notificaciones",
         description="Las 100 más recientes. Se puede filtrar por referencia.")
def listar_notificaciones(referencia: Optional[str] = None, db: Session = Depends(get_db)):
    consulta = select(Notificacion).order_by(Notificacion.id.desc()).limit(100)
    if referencia:
        consulta = consulta.where(Notificacion.referencia == referencia)
    return db.scalars(consulta).all()


@app.get("/estado", response_model=EstadoOut, tags=["Consumidor"], summary="Estado del consumidor",
         description="Indica el modo de correo y la conexión con la cola.")
def ver_estado():
    return {"modo_correo": consumer.MODO, "consumidor_conectado": consumer.estado["conectado"]}


@app.get("/logs", response_model=list[RegistroOut], tags=["Consumidor"], summary="Bitácora",
         description="Las 100 acciones más recientes. Se puede filtrar por evento_id.")
def ver_logs(evento_id: Optional[str] = None, db: Session = Depends(get_db)):
    consulta = select(Registro).order_by(Registro.id.desc()).limit(100)
    if evento_id:
        consulta = consulta.where(Registro.evento_id == evento_id)
    return db.scalars(consulta).all()


@app.post("/pruebas/mensaje-fallido", status_code=status.HTTP_202_ACCEPTED, response_model=FalloOut,
          tags=["Pruebas"], summary="Provocar un fallo controlado",
          description=f"Envía un mensaje que fallará. Tras {consumer.MAX_INTENTOS} intentos termina en notificaciones_dlq.",
          responses={503: {"description": "RabbitMQ no está disponible."}})
def enviar_mensaje_fallido(datos: FalloCreate):
    evento_id = f"FALLO-{uuid.uuid4().hex}"
    mensaje = {"evento_id": evento_id, "tipo": "inscripcion.confirmada"}  # sin "datos": inválido
    if datos.tipo == "EXCEPCION_SIMULADA":
        mensaje["simular_fallo"] = True
        mensaje["datos"] = {
            "referencia": evento_id,
            "estudiante": {"id": 1, "nombre": "Prueba de DLQ", "email": "dlq@example.com"},
            "curso": {"id": 1, "titulo": "Prueba de DLQ"},
        }
    conexion = None
    try:
        conexion = consumer.conectar()
        canal = conexion.channel()
        consumer.declarar_topologia(canal)
        canal.confirm_delivery()
        canal.basic_publish(
            exchange="", routing_key=consumer.COLA, body=json.dumps(mensaje).encode("utf-8"),
            properties=pika.BasicProperties(content_type="application/json", delivery_mode=2, message_id=evento_id),
            mandatory=True,
        )
    except pika.exceptions.AMQPError:
        raise HTTPException(status_code=503, detail="RabbitMQ no está disponible")
    finally:
        if conexion and conexion.is_open:
            conexion.close()
    return {"mensaje": "Mensaje de prueba enviado a notificaciones_queue", "evento_id": evento_id}
