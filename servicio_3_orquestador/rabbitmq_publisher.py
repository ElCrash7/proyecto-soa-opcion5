"""Publicación de eventos en RabbitMQ.

Los eventos se guardan primero en inscripciones.db y un hilo en segundo plano los envía.
Si RabbitMQ está apagado quedan pendientes y se publican cuando regresa.
"""
import json
import logging
import os
import threading
import uuid

import pika
from sqlalchemy import select

from database import SessionLocal
from models import EventoPendiente, ahora

log = logging.getLogger("uvicorn.error")

EXCHANGE = "plataforma.eventos"      # topic: enruta según la routing key
EXCHANGE_DLX = "plataforma.dlx"      # direct: recibe los mensajes fallidos

# cola: (routing keys que escucha, cola de cartas muertas)
COLAS = {
    "certificados_queue": (["curso.completado"], "certificados_dlq"),
    # curso.completado llega a las DOS colas: Publish/Subscribe
    "notificaciones_queue": (
        ["inscripcion.confirmada", "curso.completado", "certificado.generado"],
        "notificaciones_dlq",
    ),
}

despertar = threading.Event()  # avisa al hilo que hay un evento nuevo


def declarar_topologia(canal) -> None:
    """Crea exchanges y colas. Los workers deben declarar las colas con estos mismos argumentos."""
    canal.exchange_declare(exchange=EXCHANGE, exchange_type="topic", durable=True)
    canal.exchange_declare(exchange=EXCHANGE_DLX, exchange_type="direct", durable=True)
    for cola, (claves, dlq) in COLAS.items():
        canal.queue_declare(queue=dlq, durable=True)
        canal.queue_bind(queue=dlq, exchange=EXCHANGE_DLX, routing_key=dlq)
        canal.queue_declare(queue=cola, durable=True, arguments={
            "x-dead-letter-exchange": EXCHANGE_DLX,
            "x-dead-letter-routing-key": dlq,
        })
        for clave in claves:
            canal.queue_bind(queue=cola, exchange=EXCHANGE, routing_key=clave)


def nuevo_evento(tipo: str, referencia: str, curso: dict, estudiante: dict) -> EventoPendiente:
    """Arma el evento. Lleva los datos que los workers necesitan, sin leer otras bases."""
    evento_id = str(uuid.uuid4())
    mensaje = {
        "evento_id": evento_id,
        "tipo": tipo,
        "fecha": ahora().isoformat(),
        "datos": {
            "referencia": referencia,
            "estudiante": {k: estudiante[k] for k in ("id", "nombre", "email")},
            "curso": {
                "id": curso["id"],
                "titulo": curso["titulo"],
                "duracion_horas": curso["duracion_horas"],
                "instructor": curso["instructor"]["nombre"],
            },
        },
    }
    return EventoPendiente(
        evento_id=evento_id, tipo=tipo, referencia=referencia,
        contenido=json.dumps(mensaje, ensure_ascii=False),
    )


def conectar() -> pika.BlockingConnection:
    url = os.getenv("RABBITMQ_URL", "amqp://guest:guest@localhost:5672/")
    parametros = pika.URLParameters(url)
    parametros.socket_timeout = 5
    parametros.blocked_connection_timeout = 5
    return pika.BlockingConnection(parametros)


def publicar_pendientes(preparar: bool = False) -> None:
    """Envía los eventos pendientes. Con preparar=True crea las colas aunque no haya eventos."""
    with SessionLocal() as db:
        pendientes = db.scalars(
            select(EventoPendiente)
            .where(EventoPendiente.publicado_en.is_(None))
            .order_by(EventoPendiente.id)
            .limit(50)
        ).all()
        if not pendientes and not preparar:
            return
        conexion = None
        try:
            conexion = conectar()
            canal = conexion.channel()
            declarar_topologia(canal)
            canal.confirm_delivery()  # RabbitMQ confirma que recibió cada mensaje
            for evento in pendientes:
                canal.basic_publish(
                    exchange=EXCHANGE,
                    routing_key=evento.tipo,
                    body=evento.contenido.encode("utf-8"),
                    properties=pika.BasicProperties(
                        content_type="application/json",
                        delivery_mode=2,  # mensaje persistente
                        message_id=evento.evento_id,
                    ),
                    mandatory=True,  # error si ninguna cola lo recibe
                )
                evento.publicado_en = ahora()
                evento.ultimo_error = None
                db.commit()
        except Exception as error:
            for evento in pendientes:
                if evento.publicado_en is None:
                    evento.ultimo_error = f"{type(error).__name__}: {error}"[:250]
            db.commit()
            raise
        finally:
            if conexion and conexion.is_open:
                conexion.close()


def ciclo_publicador(detener: threading.Event) -> None:
    preparado = False
    con_error = False
    while not detener.is_set():
        try:
            publicar_pendientes(preparar=not preparado)
            preparado = True
            if con_error:
                log.info("RabbitMQ disponible de nuevo")
            con_error = False
        except Exception as error:  # el hilo nunca debe morir
            if not con_error:
                log.warning("No se pudo publicar; se reintentará (%s)", type(error).__name__)
            con_error = True
        despertar.wait(3)
        despertar.clear()
