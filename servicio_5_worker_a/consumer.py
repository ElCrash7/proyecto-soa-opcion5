"""Workers que compiten por certificados_queue (Competing Consumers).

Cada worker: toma un mensaje, genera el diploma PDF, publica certificado.generado y hace ACK.
Si falla, reintenta; al agotar los intentos hace NACK y RabbitMQ lo manda a certificados_dlq.
"""
import hashlib
import hmac
import io
import json
import logging
import os
import threading
import uuid
from pathlib import Path

import pika
from dotenv import load_dotenv
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import landscape, letter
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas
from sqlalchemy import select

from database import SessionLocal
from models import Certificado, Registro, ahora
from schemas import EventoCursoCompletado

load_dotenv(Path(__file__).resolve().parent.parent / ".env")
log = logging.getLogger("uvicorn.error")

EXCHANGE = "plataforma.eventos"
EXCHANGE_DLX = "plataforma.dlx"
COLA = "certificados_queue"
DLQ = "certificados_dlq"

NUM_WORKERS = int(os.getenv("NUM_WORKERS", "2"))
MAX_INTENTOS = 3
PAUSA_REINTENTO = 2
SEGUNDOS_RENDER = float(os.getenv("SEGUNDOS_RENDER", "4"))  # simula la tarea pesada
URL_PUBLICA = os.getenv("CERTIFICADOS_URL_PUBLICA", "http://localhost:8005")
FIRMA_SECRETA = os.getenv("FIRMA_SECRETA") or "clave-solo-para-desarrollo"

estado_workers: dict[str, bool] = {}


# ---------- RabbitMQ ----------

def conectar() -> pika.BlockingConnection:
    url = os.getenv("RABBITMQ_URL", "amqp://guest:guest@localhost:5672/")
    parametros = pika.URLParameters(url)
    parametros.socket_timeout = 5
    parametros.blocked_connection_timeout = 5
    return pika.BlockingConnection(parametros)


def declarar_topologia(canal) -> None:
    """Mismos argumentos que en el orquestador; si difieren, RabbitMQ responde PRECONDITION_FAILED."""
    canal.exchange_declare(exchange=EXCHANGE, exchange_type="topic", durable=True)
    canal.exchange_declare(exchange=EXCHANGE_DLX, exchange_type="direct", durable=True)
    colas = {
        COLA: (["curso.completado"], DLQ),
        # También se declara la cola de notificaciones para no perder certificado.generado
        "notificaciones_queue": (
            ["inscripcion.confirmada", "curso.completado", "certificado.generado"],
            "notificaciones_dlq",
        ),
    }
    for cola, (claves, dlq) in colas.items():
        canal.queue_declare(queue=dlq, durable=True)
        canal.queue_bind(queue=dlq, exchange=EXCHANGE_DLX, routing_key=dlq)
        canal.queue_declare(queue=cola, durable=True, arguments={
            "x-dead-letter-exchange": EXCHANGE_DLX,
            "x-dead-letter-routing-key": dlq,
        })
        for clave in claves:
            canal.queue_bind(queue=cola, exchange=EXCHANGE, routing_key=clave)


# ---------- Diploma ----------

def firmar(c: Certificado) -> str:
    """Sello digital: si cambia algún dato, la verificación falla."""
    datos = json.dumps([c.codigo, c.referencia, c.estudiante_nombre, c.curso_titulo,
                        c.duracion_horas, c.instructor, c.insignia, c.fecha_emision], ensure_ascii=False)
    return hmac.new(FIRMA_SECRETA.encode(), datos.encode(), hashlib.sha256).hexdigest()


def centrar(pdf, texto: str, y: float, fuente: str, tamano: int, color: str, maximo: float = 640) -> None:
    while tamano > 8 and stringWidth(texto, fuente, tamano) > maximo:
        tamano -= 1  # los textos largos se reducen para que quepan
    pdf.setFont(fuente, tamano)
    pdf.setFillColor(HexColor(color))
    pdf.drawCentredString(landscape(letter)[0] / 2, y, texto)


def generar_pdf(c: Certificado) -> bytes:
    memoria = io.BytesIO()
    ancho, alto = landscape(letter)
    pdf = canvas.Canvas(memoria, pagesize=(ancho, alto))
    pdf.setTitle(f"Certificado - {c.curso_titulo}")

    pdf.setStrokeColor(HexColor("#2c3e50"))
    pdf.setLineWidth(6)
    pdf.rect(24, 24, ancho - 48, alto - 48)
    pdf.setStrokeColor(HexColor("#3498db"))
    pdf.setLineWidth(1.5)
    pdf.rect(36, 36, ancho - 72, alto - 72)

    centrar(pdf, "PLATAFORMA DE CURSOS EN LÍNEA", 525, "Helvetica-Bold", 14, "#3498db")
    centrar(pdf, "CERTIFICADO DE FINALIZACIÓN", 480, "Helvetica-Bold", 28, "#2c3e50")
    centrar(pdf, "Se otorga a", 438, "Helvetica", 13, "#555555")
    centrar(pdf, c.estudiante_nombre, 395, "Helvetica-Bold", 30, "#1a1a1a")
    centrar(pdf, "por completar el curso", 355, "Helvetica", 13, "#555555")
    centrar(pdf, c.curso_titulo, 320, "Helvetica-Bold", 20, "#2c3e50")
    centrar(pdf, f"Duración: {c.duracion_horas} horas   |   Instructor: {c.instructor}", 290,
            "Helvetica", 12, "#555555")
    centrar(pdf, f"Fecha de emisión (UTC): {c.fecha_emision}", 270, "Helvetica", 11, "#555555")

    # Insignia digital: un medallón con una marca de verificación
    x, y = ancho / 2, 190
    pdf.setFillColor(HexColor("#3498db"))
    pdf.circle(x, y, 44, stroke=0, fill=1)
    pdf.setStrokeColor(HexColor("#ffffff"))
    pdf.setLineWidth(2)
    pdf.circle(x, y, 37, stroke=1, fill=0)
    pdf.setLineWidth(7)
    pdf.setLineCap(1)
    pdf.line(x - 17, y, x - 5, y - 13)
    pdf.line(x - 5, y - 13, x + 19, y + 14)
    centrar(pdf, f"Insignia digital — {c.insignia}", 128, "Helvetica-Bold", 10, "#2c3e50")

    centrar(pdf, f"Firma digital (HMAC-SHA256): {c.firma}", 90, "Courier", 8, "#555555")
    centrar(pdf, f"Verificar: {URL_PUBLICA}/certificados/verificar/{c.codigo}", 74, "Helvetica", 9, "#555555")
    centrar(pdf, "Proyecto académico de demostración", 54, "Helvetica-Oblique", 8, "#777777")

    pdf.showPage()
    pdf.save()
    return memoria.getvalue()


def crear_certificado(evento: EventoCursoCompletado, worker: str) -> Certificado:
    d = evento.datos
    certificado = Certificado(
        codigo=uuid.uuid4().hex,
        referencia=d.referencia,
        estudiante_id=d.estudiante.id,
        estudiante_nombre=d.estudiante.nombre,
        estudiante_email=d.estudiante.email,
        curso_id=d.curso.id,
        curso_titulo=d.curso.titulo,
        duracion_horas=d.curso.duracion_horas,
        instructor=d.curso.instructor,
        insignia=f"Curso completado: {d.curso.titulo}"[:180],
        fecha_emision=ahora().date().isoformat(),
        worker=worker,
        evento_publicado=False,
    )
    certificado.firma = firmar(certificado)
    certificado.pdf = generar_pdf(certificado)
    return certificado


def publicar_generado(canal, c: Certificado) -> None:
    # El ID depende de la inscripción: si se repite, :8006 puede reconocerlo
    evento_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"certificado.generado:{c.referencia}"))
    mensaje = {
        "evento_id": evento_id,
        "tipo": "certificado.generado",
        "fecha": ahora().isoformat(),
        "datos": {
            "referencia": c.referencia,
            "estudiante": {"id": c.estudiante_id, "nombre": c.estudiante_nombre, "email": c.estudiante_email},
            "curso": {"id": c.curso_id, "titulo": c.curso_titulo},
            "certificado": {
                "codigo": c.codigo,
                "url": f"{URL_PUBLICA}/certificados/{c.codigo}/pdf",
            },
        },
    }
    canal.basic_publish(
        exchange=EXCHANGE,
        routing_key="certificado.generado",
        body=json.dumps(mensaje, ensure_ascii=False).encode("utf-8"),
        properties=pika.BasicProperties(content_type="application/json", delivery_mode=2, message_id=evento_id),
        mandatory=True,
    )


# ---------- Consumo ----------

def anotar(worker, accion, evento_id, referencia, intento, detalle) -> None:
    with SessionLocal() as db:
        db.add(Registro(worker=worker, accion=accion, evento_id=evento_id,
                        referencia=referencia, intento=intento, detalle=detalle[:250]))
        db.commit()
    log.info("[%s] %s intento %s: %s", worker, accion, intento, detalle[:120])


def procesar(conexion, canal, cuerpo: bytes, worker: str) -> tuple[str, str]:
    """Devuelve (acción, referencia). Cualquier error se convierte en reintento."""
    evento = EventoCursoCompletado.model_validate_json(cuerpo)
    if evento.simular_fallo:
        raise RuntimeError("Excepción simulada al renderizar el diploma")
    referencia = evento.datos.referencia

    with SessionLocal() as db:
        consulta = select(Certificado).where(Certificado.referencia == referencia)
        certificado = db.scalar(consulta)
        accion = "DUPLICADO"
        if certificado is None:
            db.rollback()
            # Espera de la tarea pesada. sleep() de pika mantiene vivos los heartbeats
            conexion.sleep(SEGUNDOS_RENDER)
            certificado = crear_certificado(evento, worker)
            db.add(certificado)
            db.commit()  # si otro worker ganó, la restricción única provoca un reintento
            accion = "PROCESADO"
        if not certificado.evento_publicado:
            publicar_generado(canal, certificado)
            certificado.evento_publicado = True
            db.commit()
    return accion, referencia


def manejar(conexion, canal, metodo, propiedades, cuerpo: bytes, worker: str) -> None:
    intento = int((propiedades.headers or {}).get("x-intentos", 0)) + 1
    evento_id = propiedades.message_id
    try:
        accion, referencia = procesar(conexion, canal, cuerpo, worker)
    except pika.exceptions.AMQPError:
        raise  # problema con RabbitMQ: sin ACK, el mensaje se vuelve a entregar
    except Exception as error:
        detalle = f"{type(error).__name__}: {error}"
        if intento < MAX_INTENTOS:
            anotar(worker, "REINTENTO", evento_id, None, intento, detalle)
            conexion.sleep(PAUSA_REINTENTO)
            # Se publica una copia con el contador y después se confirma la original
            canal.basic_publish(
                exchange="", routing_key=COLA, body=cuerpo,
                properties=pika.BasicProperties(
                    content_type="application/json", delivery_mode=2,
                    message_id=evento_id, headers={"x-intentos": intento}),
                mandatory=True,
            )
            canal.basic_ack(delivery_tag=metodo.delivery_tag)
        else:
            anotar(worker, "ENVIADO_DLQ", evento_id, None, intento, detalle)
            # NACK sin requeue: RabbitMQ lo enruta a certificados_dlq
            canal.basic_nack(delivery_tag=metodo.delivery_tag, requeue=False)
        return
    canal.basic_ack(delivery_tag=metodo.delivery_tag)
    detalle = "Certificado generado" if accion == "PROCESADO" else "Ya existía; no se generó otro"
    anotar(worker, accion, evento_id, referencia, intento, detalle)


def ciclo_worker(nombre: str, detener: threading.Event) -> None:
    """Cada worker usa su propia conexión: pika no se comparte entre hilos."""
    while not detener.is_set():
        conexion = None
        try:
            conexion = conectar()
            canal = conexion.channel()
            declarar_topologia(canal)
            canal.confirm_delivery()
            canal.basic_qos(prefetch_count=1)  # reparto justo: un mensaje a la vez
            estado_workers[nombre] = True
            log.info("[%s] escuchando %s", nombre, COLA)
            for metodo, propiedades, cuerpo in canal.consume(COLA, inactivity_timeout=1):
                if detener.is_set():
                    break
                if metodo is not None:
                    manejar(conexion, canal, metodo, propiedades, cuerpo, nombre)
        except Exception as error:  # el worker nunca debe morir
            log.warning("[%s] se reconectará (%s)", nombre, type(error).__name__)
        finally:
            estado_workers[nombre] = False
            try:
                if conexion and conexion.is_open:
                    conexion.close()
            except Exception:
                pass
        detener.wait(3)
