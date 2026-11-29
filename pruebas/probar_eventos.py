"""Prueba la publicación de eventos. Requiere RabbitMQ y :8001 a :8004 encendidos.

Todavía no hay workers: los mensajes deben ACUMULARSE en las colas.
"""
import os
import sys
import time
import uuid
from pathlib import Path

import httpx
import pika
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")
CURSOS, ESTUDIANTES = "http://127.0.0.1:8001", "http://127.0.0.1:8002"
INSCRIPCIONES = "http://127.0.0.1:8003"
fallos = 0


def revisar(nombre, condicion, detalle=""):
    global fallos
    print(f"[{'OK' if condicion else 'FALLO'}] {nombre}")
    if not condicion:
        fallos += 1
        print("        ", detalle)


def mensajes(cola):
    """Cuántos mensajes esperan en la cola (no los consume)."""
    url = os.getenv("RABBITMQ_URL", "amqp://guest:guest@localhost:5672/")
    conexion = pika.BlockingConnection(pika.URLParameters(url))
    try:
        return conexion.channel().queue_declare(queue=cola, passive=True).method.message_count
    finally:
        conexion.close()


with httpx.Client(timeout=30) as api:
    for url in (CURSOS, ESTUDIANTES, INSCRIPCIONES, "http://127.0.0.1:8004"):
        try:
            api.get(f"{url}/health").raise_for_status()
        except httpx.HTTPError:
            sys.exit(f"Enciende primero el servicio {url}")

    time.sleep(4)  # deja publicar eventos anteriores y crear las colas
    antes = {c: mensajes(c) for c in ("certificados_queue", "notificaciones_queue")}

    r = api.post(f"{ESTUDIANTES}/estudiantes", json={
        "nombre": "Alumno de Eventos", "email": f"eventos-{uuid.uuid4().hex[:10]}@example.com"})
    r.raise_for_status()
    alumno = r.json()["id"]
    profe = api.get(f"{CURSOS}/instructores").json()[0]["id"]
    r = api.post(f"{CURSOS}/cursos", json={
        "titulo": "ZZ prueba de eventos", "descripcion": "Curso temporal para probar RabbitMQ.",
        "precio": 100, "cupo_maximo": 5, "instructor_id": profe,
        "temas": [{"titulo": "Tema de prueba", "horas": 2}]})
    r.raise_for_status()
    curso = r.json()["id"]

    def inscribir(metodo):
        return api.post(f"{INSCRIPCIONES}/inscripciones", json={
            "estudiante_id": alumno, "curso_id": curso, "metodo_pago": metodo})

    def eventos(ref, esperar=0):
        """Eventos de una inscripción, esperando a que se publiquen."""
        for _ in range(30):
            lista = [e for e in api.get(f"{INSCRIPCIONES}/eventos").json() if e["referencia"] == ref]
            if len(lista) >= esperar and all(e["publicado"] for e in lista):
                break
            time.sleep(0.5)
        return lista

    rechazada = inscribir("SIMULAR_RECHAZO").json()["detail"]["referencia"]
    revisar("Un rechazo no genera eventos", eventos(rechazada) == [])
    r = api.post(f"{INSCRIPCIONES}/inscripciones/{rechazada}/completar")
    revisar("No completa una rechazada", r.status_code == 409, r.text)

    r = inscribir("SIMULAR_APROBADO")
    revisar("Inscripción confirmada", r.status_code == 201, r.text)
    if r.status_code != 201:
        sys.exit(1)
    ref = r.json()["referencia"]
    lista = eventos(ref, 1)
    revisar("Publica inscripcion.confirmada",
            [e["tipo"] for e in lista] == ["inscripcion.confirmada"] and lista[0]["publicado"], lista)

    r = api.post(f"{INSCRIPCIONES}/inscripciones/{ref}/completar")
    revisar("Completar responde 202", r.status_code == 202, r.text)
    primero = r.json().get("evento_id")
    r = api.post(f"{INSCRIPCIONES}/inscripciones/{ref}/completar")
    revisar("Repetir no crea otro evento", r.json().get("evento_id") == primero, r.text)
    avance = api.get(f"{ESTUDIANTES}/estudiantes/{alumno}/avance").json()
    revisar("Avance al 100% en :8002", bool(avance) and avance[0]["completado"], avance)
    lista = eventos(ref, 2)
    revisar("Publica curso.completado", len(lista) == 2 and all(e["publicado"] for e in lista), lista)

    nuevos = {c: mensajes(c) - antes[c] for c in antes}
    revisar("certificados_queue recibe 1 mensaje", nuevos["certificados_queue"] == 1, nuevos)
    revisar("notificaciones_queue recibe 2 mensajes", nuevos["notificaciones_queue"] == 2, nuevos)
    r = api.post(f"{INSCRIPCIONES}/inscripciones/NO-EXISTE/completar")
    revisar("Inscripción inexistente", r.status_code == 404, r.text)

print(f"\n{'TODO CORRECTO' if fallos == 0 else f'{fallos} prueba(s) fallaron'}")
sys.exit(1 if fallos else 0)
