"""Consumidor de notificaciones_queue: envía correos con Resend o los simula."""
import html
import logging
import os
import threading
from pathlib import Path

import httpx
import pika
from dotenv import load_dotenv
from sqlalchemy import select

from database import SessionLocal
from models import Notificacion, Registro
from schemas import Evento

load_dotenv(Path(__file__).resolve().parent.parent / ".env")
log = logging.getLogger("uvicorn.error")

EXCHANGE = "plataforma.eventos"
EXCHANGE_DLX = "plataforma.dlx"
COLA = "notificaciones_queue"
DLQ = "notificaciones_dlq"
CLAVES = ["inscripcion.confirmada", "curso.completado", "certificado.generado"]

MAX_INTENTOS = 3
PAUSA_REINTENTO = 2
# Por seguridad, si no se configura nada NO se envían correos
MODO = "real" if os.getenv("EMAIL_MODO", "simulado").strip().lower() == "real" else "simulado"
DOMINIOS_DE_PRUEBA = ("example.com", "example.org", "example.net")

estado = {"conectado": False}


# ---------- RabbitMQ ----------

def conectar() -> pika.BlockingConnection:
    url = os.getenv("RABBITMQ_URL", "amqp://guest:guest@localhost:5672/")
    parametros = pika.URLParameters(url)
    parametros.socket_timeout = 5
    parametros.blocked_connection_timeout = 5
    return pika.BlockingConnection(parametros)


def declarar_topologia(canal) -> None:
    """Mismos argumentos que en :8003 y :8005."""
    canal.exchange_declare(exchange=EXCHANGE, exchange_type="topic", durable=True)
    canal.exchange_declare(exchange=EXCHANGE_DLX, exchange_type="direct", durable=True)
    canal.queue_declare(queue=DLQ, durable=True)
    canal.queue_bind(queue=DLQ, exchange=EXCHANGE_DLX, routing_key=DLQ)
    canal.queue_declare(queue=COLA, durable=True, arguments={
        "x-dead-letter-exchange": EXCHANGE_DLX,
        "x-dead-letter-routing-key": DLQ,
    })
    for clave in CLAVES:
        canal.queue_bind(queue=COLA, exchange=EXCHANGE, routing_key=clave)


# ---------- Correo ----------

def redactar(evento: Evento) -> tuple[str, str]:
    """Devuelve (asunto, html). Usa solo datos del evento para que un reintento sea idéntico."""
    nombre = html.escape(evento.datos.estudiante.nombre)
    curso = html.escape(evento.datos.curso.titulo)
    if evento.tipo == "inscripcion.confirmada":
        asunto = "Inscripción confirmada"
        texto = f"<p>Tu inscripción al curso <strong>{curso}</strong> quedó confirmada.</p>"
    elif evento.tipo == "curso.completado":
        asunto = "¡Completaste tu curso!"
        texto = f"<p>Completaste <strong>{curso}</strong>. Tu certificado se está preparando.</p>"
    else:
        asunto = "Tu certificado está listo"
        url = html.escape(evento.datos.certificado.url, quote=True)
        texto = (f"<p>Ya está disponible tu certificado del curso <strong>{curso}</strong>.</p>"
                 f'<p><a href="{url}">Ver mi certificado</a></p>')
    cuerpo = (f"<h2>Plataforma de Cursos en Línea</h2><p>Hola, {nombre}:</p>{texto}"
              "<p><small>Proyecto académico de demostración.</small></p>")
    return asunto, cuerpo


def es_de_prueba(correo: str) -> bool:
    return correo.rsplit("@", 1)[-1].lower() in DOMINIOS_DE_PRUEBA


def enviar_correo(evento: Evento, asunto: str, cuerpo: str) -> tuple[str, str | None]:
    """Devuelve (estado, id de Resend). Lanza una excepción si el envío falla."""
    destino = evento.datos.estudiante.email
    if MODO == "simulado" or es_de_prueba(destino):
        return "SIMULADO", None
    clave, remitente = os.getenv("RESEND_API_KEY"), os.getenv("RESEND_FROM")
    if not clave or not remitente:
        raise RuntimeError("Faltan RESEND_API_KEY o RESEND_FROM en .env")
    respuesta = httpx.post(
        "https://api.resend.com/emails",
        headers={
            "Authorization": f"Bearer {clave}",
            # Si se repite en 24 h, Resend no envía el correo otra vez
            "Idempotency-Key": evento.evento_id,
        },
        json={"from": remitente, "to": [destino], "subject": asunto, "html": cuerpo},
        timeout=10,
    )
    if not respuesta.is_success:
        raise RuntimeError(f"Resend respondió {respuesta.status_code}: {respuesta.text[:150]}")
    return "ENVIADO", respuesta.json().get("id")


# ---------- Consumo ----------

def anotar(worker, accion, evento_id, intento, detalle) -> None:
    with SessionLocal() as db:
        db.add(Registro(worker=worker, accion=accion, evento_id=evento_id,
                        intento=intento, detalle=detalle[:250]))
        db.commit()
    log.info("[%s] %s intento %s: %s", worker, accion, intento, detalle[:120])


def procesar(cuerpo: bytes) -> tuple[str, str]:
    """Devuelve (acción, detalle)."""
    evento = Evento.model_validate_json(cuerpo)
    if evento.simular_fallo:
        raise RuntimeError("Excepción simulada al enviar la notificación")
    with SessionLocal() as db:
        if db.scalar(select(Notificacion).where(Notificacion.evento_id == evento.evento_id)):
            return "DUPLICADO", "Ya se había notificado; no se envió otra vez"
        db.rollback()
        asunto, mensaje = redactar(evento)
        resultado, proveedor_id = enviar_correo(evento, asunto, mensaje)
        certificado = evento.datos.certificado
        db.add(Notificacion(
            evento_id=evento.evento_id, tipo=evento.tipo, referencia=evento.datos.referencia,
            destinatario=evento.datos.estudiante.email, asunto=asunto,
            enlace=certificado.url if certificado else None,
            estado=resultado, proveedor_id=proveedor_id,
        ))
        db.commit()
    return "PROCESADO", f"Correo {resultado}: {asunto}"


def manejar(conexion, canal, metodo, propiedades, cuerpo: bytes, worker: str) -> None:
    intento = int((propiedades.headers or {}).get("x-intentos", 0)) + 1
    evento_id = propiedades.message_id
    try:
        accion, detalle = procesar(cuerpo)
    except pika.exceptions.AMQPError:
        raise
    except Exception as error:
        detalle = f"{type(error).__name__}: {error}"
        if intento < MAX_INTENTOS:
            anotar(worker, "REINTENTO", evento_id, intento, detalle)
            conexion.sleep(PAUSA_REINTENTO)
            canal.basic_publish(
                exchange="", routing_key=COLA, body=cuerpo,
                properties=pika.BasicProperties(
                    content_type="application/json", delivery_mode=2,
                    message_id=evento_id, headers={"x-intentos": intento}),
                mandatory=True,
            )
            canal.basic_ack(delivery_tag=metodo.delivery_tag)
        else:
            anotar(worker, "ENVIADO_DLQ", evento_id, intento, detalle)
            canal.basic_nack(delivery_tag=metodo.delivery_tag, requeue=False)
        return
    canal.basic_ack(delivery_tag=metodo.delivery_tag)
    anotar(worker, accion, evento_id, intento, detalle)


def ciclo_worker(nombre: str, detener: threading.Event) -> None:
    while not detener.is_set():
        conexion = None
        try:
            conexion = conectar()
            canal = conexion.channel()
            declarar_topologia(canal)
            canal.confirm_delivery()
            canal.basic_qos(prefetch_count=1)
            estado["conectado"] = True
            log.info("[%s] escuchando %s (correo en modo %s)", nombre, COLA, MODO)
            for metodo, propiedades, cuerpo in canal.consume(COLA, inactivity_timeout=1):
                if detener.is_set():
                    break
                if metodo is not None:
                    manejar(conexion, canal, metodo, propiedades, cuerpo, nombre)
        except Exception as error:
            log.warning("[%s] se reconectará (%s)", nombre, type(error).__name__)
        finally:
            estado["conectado"] = False
            try:
                if conexion and conexion.is_open:
                    conexion.close()
            except Exception:
                pass
        detener.wait(3)
