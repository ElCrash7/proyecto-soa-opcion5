"""Prueba el flujo completo con los 6 servicios y RabbitMQ.

Usa solo correos @example.com: nunca se envían, aunque EMAIL_MODO sea real.
"""
import json
import os
import sys
import time
import uuid
from pathlib import Path

import httpx
import pika
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")
URL = {p: f"http://127.0.0.1:{p}" for p in range(8001, 8007)}
fallos = 0


def revisar(nombre, condicion, detalle=""):
    global fallos
    print(f"[{'OK' if condicion else 'FALLO'}] {nombre}")
    if not condicion:
        fallos += 1
        print("        ", detalle)


def rabbit():
    return pika.BlockingConnection(pika.URLParameters(
        os.getenv("RABBITMQ_URL", "amqp://guest:guest@localhost:5672/")))


def en_dlq():
    conexion = rabbit()
    try:
        return conexion.channel().queue_declare(queue="notificaciones_dlq", passive=True).method.message_count
    finally:
        conexion.close()


def esperar(funcion, segundos):
    limite = time.time() + segundos
    resultado = funcion()
    while not resultado and time.time() < limite:
        time.sleep(1)
        resultado = funcion()
    return resultado


with httpx.Client(timeout=30) as api:
    for url in URL.values():
        try:
            api.get(f"{url}/health").raise_for_status()
        except httpx.HTTPError:
            sys.exit(f"Enciende primero el servicio {url}")

    def conectado():
        return api.get(f"{URL[8006]}/estado").json()["consumidor_conectado"]

    revisar("Consumidor conectado", esperar(conectado, 20))

    r = api.post(f"{URL[8002]}/estudiantes", json={
        "nombre": "Alumno de Notificaciones", "email": f"avisos-{uuid.uuid4().hex[:10]}@example.com"})
    r.raise_for_status()
    alumno = r.json()
    profe = api.get(f"{URL[8001]}/instructores").json()[0]["id"]
    r = api.post(f"{URL[8001]}/cursos", json={
        "titulo": "ZZ prueba de notificaciones", "descripcion": "Curso temporal para probar correos.",
        "precio": 100, "cupo_maximo": 5, "instructor_id": profe,
        "temas": [{"titulo": "Tema de prueba", "horas": 2}]})
    r.raise_for_status()
    r = api.post(f"{URL[8003]}/inscripciones", json={
        "estudiante_id": alumno["id"], "curso_id": r.json()["id"], "metodo_pago": "SIMULAR_APROBADO"})
    revisar("Inscripción confirmada", r.status_code == 201, r.text)
    if r.status_code != 201:
        sys.exit(1)
    ref = r.json()["referencia"]
    r = api.post(f"{URL[8003]}/inscripciones/{ref}/completar")
    revisar("Curso completado", r.status_code == 202, r.text)
    print("     Esperando notificaciones (si hay mensajes acumulados, tarda más)...")

    def notificaciones(referencia=ref):
        return api.get(f"{URL[8006]}/notificaciones", params={"referencia": referencia}).json()

    esperar(lambda: len(notificaciones()) >= 3, 180)
    lista = notificaciones()
    revisar("Llegan los 3 eventos",
            sorted(n["tipo"] for n in lista) == ["certificado.generado", "curso.completado", "inscripcion.confirmada"],
            lista)
    revisar("Los @example.com solo se simulan", bool(lista) and all(n["estado"] == "SIMULADO" for n in lista), lista)
    enlaces = [n["enlace"] for n in lista if n["enlace"]]
    pdf = api.get(enlaces[0]) if len(enlaces) == 1 else None
    revisar("El enlace abre el diploma PDF", pdf is not None and pdf.content.startswith(b"%PDF"), enlaces)

    def logs(evento_id):
        return api.get(f"{URL[8006]}/logs", params={"evento_id": evento_id}).json()

    # El mismo evento dos veces
    repetido = f"REPETIDO-{uuid.uuid4().hex}"
    mensaje = {"evento_id": repetido, "tipo": "inscripcion.confirmada", "datos": {
        "referencia": repetido,
        "estudiante": {k: alumno[k] for k in ("id", "nombre", "email")},
        "curso": {"id": 1, "titulo": "Prueba de duplicados"}}}
    conexion = rabbit()
    canal = conexion.channel()
    for _ in range(2):
        canal.basic_publish(exchange="", routing_key="notificaciones_queue", body=json.dumps(mensaje),
                            properties=pika.BasicProperties(message_id=repetido, delivery_mode=2))
    conexion.close()
    esperar(lambda: len(logs(repetido)) >= 2, 60)
    acciones = sorted(x["accion"] for x in logs(repetido))
    revisar("Un evento repetido notifica una sola vez",
            acciones == ["DUPLICADO", "PROCESADO"] and len(notificaciones(repetido)) == 1, acciones)

    antes = en_dlq()
    for tipo in ("EXCEPCION_SIMULADA", "PAYLOAD_INVALIDO"):
        r = api.post(f"{URL[8006]}/pruebas/mensaje-fallido", json={"tipo": tipo})
        revisar(f"Enviar fallo {tipo}", r.status_code == 202, r.text)
        evento = r.json()["evento_id"]
        esperar(lambda: any(x["accion"] == "ENVIADO_DLQ" for x in logs(evento)), 40)
        acciones = [x["accion"] for x in reversed(logs(evento))]
        revisar(f"{tipo}: 3 intentos y a la DLQ",
                acciones == ["REINTENTO", "REINTENTO", "ENVIADO_DLQ"], acciones)
    revisar("notificaciones_dlq recibe 2 mensajes", esperar(lambda: en_dlq() - antes == 2, 10), en_dlq() - antes)
    revisar("El consumidor sigue activo", conectado())

print(f"\n{'TODO CORRECTO' if fallos == 0 else f'{fallos} prueba(s) fallaron'}")
sys.exit(1 if fallos else 0)
