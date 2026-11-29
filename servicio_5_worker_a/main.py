"""Servicio de Emisión de Certificados (:8005): API de consulta + workers de RabbitMQ."""
import os
import hmac
import json
import threading
import uuid
from contextlib import asynccontextmanager
from typing import Optional

import pika
from fastapi import Depends, FastAPI, HTTPException, Response, status
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import select
from sqlalchemy.orm import Session, defer

import consumer
from database import Base, engine, get_db
from models import Certificado, Registro
from schemas import (
    CertificadoOut,
    FalloCreate,
    FalloOut,
    RegistroOut,
    SaludOut,
    VerificacionOut,
    WorkerOut,
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
    if consumer.FIRMA_SECRETA == "clave-solo-para-desarrollo":
        consumer.log.warning("Define FIRMA_SECRETA en .env; se está usando una clave de desarrollo")
    # Los workers corren en hilos aparte: la API HTTP no se bloquea
    detener = threading.Event()
    hilos = [
        threading.Thread(target=consumer.ciclo_worker, args=(f"worker-{n}", detener), daemon=True)
        for n in range(1, consumer.NUM_WORKERS + 1)
    ]
    for hilo in hilos:
        hilo.start()
    yield
    detener.set()
    for hilo in hilos:
        hilo.join(timeout=10)


app = FastAPI(
    title="Servicio de Emisión de Certificados",
    version="1.0.0",
    description="Genera en segundo plano diplomas PDF con insignia y firma digital. "
                "Consume certificados_queue y publica certificado.generado. Base de datos: certificados.db.",
    openapi_tags=[
        {"name": "Certificados", "description": "Consulta, descarga y verificación."},
        {"name": "Workers", "description": "Estado y bitácora de los consumidores."},
        {"name": "Pruebas", "description": "Provoca fallos controlados para demostrar la DLQ."},
        {"name": "Salud", "description": "Estado del servicio."},
    ],
    lifespan=lifespan,
)

# CORS: orígenes web que pueden llamar a esta API (en Render se define FRONTEND_ORIGINS)
ORIGENES = os.getenv("FRONTEND_ORIGINS", "http://localhost:5500,http://127.0.0.1:5500")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip().rstrip("/") for o in ORIGENES.split(",") if o.strip()],
    allow_methods=["*"],
    allow_headers=["*"],
)


def buscar_por_codigo(db: Session, codigo: str) -> Certificado:
    certificado = db.scalar(select(Certificado).where(Certificado.codigo == codigo))
    if not certificado:
        raise HTTPException(status_code=404, detail="Certificado no encontrado")
    return certificado


@app.get("/health", response_model=SaludOut, tags=["Salud"], summary="Verificar el servicio",
         description="Permite comprobar que el servicio está encendido.")
def salud():
    return {"servicio": "certificados", "estado": "ok"}


@app.get("/certificados", response_model=list[CertificadoOut], tags=["Certificados"],
         summary="Listar certificados", description="Los 100 más recientes. Se puede filtrar por referencia.")
def listar_certificados(referencia: Optional[str] = None, db: Session = Depends(get_db)):
    consulta = select(Certificado).options(defer(Certificado.pdf)).order_by(Certificado.id.desc()).limit(100)
    if referencia:
        consulta = consulta.where(Certificado.referencia == referencia)
    return db.scalars(consulta).all()


@app.get("/certificados/verificar/{codigo}", response_model=VerificacionOut, tags=["Certificados"],
         summary="Verificar un certificado", description="Recalcula el sello digital de los datos registrados.",
         responses={404: {"description": "Certificado no encontrado."}})
def verificar_certificado(codigo: str, db: Session = Depends(get_db)):
    c = buscar_por_codigo(db, codigo)
    return {"valido": hmac.compare_digest(c.firma, consumer.firmar(c)),
            "estudiante_nombre": c.estudiante_nombre, "curso_titulo": c.curso_titulo,
            "fecha_emision": c.fecha_emision}


@app.get("/certificados/{codigo}/pdf", tags=["Certificados"], summary="Ver el diploma PDF",
         description="Entrega el PDF generado por un worker.", response_class=Response,
         responses={200: {"content": {"application/pdf": {}}, "description": "Diploma en PDF."},
                    404: {"description": "Certificado no encontrado."}})
def descargar_pdf(codigo: str, db: Session = Depends(get_db)):
    certificado = buscar_por_codigo(db, codigo)
    return Response(content=certificado.pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="certificado-{certificado.codigo}.pdf"'})


@app.get("/workers", response_model=list[WorkerOut], tags=["Workers"], summary="Estado de los workers",
         description="Indica cuáles están conectados a la cola.")
def ver_workers():
    return [{"worker": n, "conectado": c} for n, c in sorted(consumer.estado_workers.items())]


@app.get("/logs", response_model=list[RegistroOut], tags=["Workers"], summary="Bitácora de los workers",
         description="Las 100 acciones más recientes. Se puede filtrar por evento_id.")
def ver_logs(evento_id: Optional[str] = None, db: Session = Depends(get_db)):
    consulta = select(Registro).order_by(Registro.id.desc()).limit(100)
    if evento_id:
        consulta = consulta.where(Registro.evento_id == evento_id)
    return db.scalars(consulta).all()


@app.post("/pruebas/mensaje-fallido", status_code=status.HTTP_202_ACCEPTED, response_model=FalloOut,
          tags=["Pruebas"], summary="Provocar un fallo controlado",
          description=f"Envía un mensaje que fallará. Tras {consumer.MAX_INTENTOS} intentos termina en certificados_dlq.",
          responses={503: {"description": "RabbitMQ no está disponible."}})
def enviar_mensaje_fallido(datos: FalloCreate):
    evento_id = f"FALLO-{uuid.uuid4().hex}"
    mensaje = {"evento_id": evento_id, "tipo": "curso.completado"}  # sin "datos": payload inválido
    if datos.tipo == "EXCEPCION_SIMULADA":
        mensaje["simular_fallo"] = True
        mensaje["datos"] = {
            "referencia": evento_id,
            "estudiante": {"id": 1, "nombre": "Prueba de DLQ", "email": "dlq@example.com"},
            "curso": {"id": 1, "titulo": "Prueba de DLQ", "duracion_horas": 1, "instructor": "Prueba"},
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
    return {"mensaje": "Mensaje de prueba enviado a certificados_queue", "evento_id": evento_id}
