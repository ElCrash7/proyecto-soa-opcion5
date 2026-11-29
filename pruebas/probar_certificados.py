"""Prueba :8005. Requiere RabbitMQ y los servicios :8001 a :8005 encendidos."""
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
CURSOS, ESTUDIANTES = "http://127.0.0.1:8001", "http://127.0.0.1:8002"
INSCRIPCIONES, CERTIFICADOS = "http://127.0.0.1:8003", "http://127.0.0.1:8005"
fallos = 0


def revisar(nombre, condicion, detalle=""):
    global fallos
    print(f"[{'OK' if condicion else 'FALLO'}] {nombre}")
    if not condicion:
        fallos += 1
        print("        ", detalle)


def rabbit():
    url = os.getenv("RABBITMQ_URL", "amqp://guest:guest@localhost:5672/")
    return pika.BlockingConnection(pika.URLParameters(url))


def en_dlq():
    conexion = rabbit()
    try:
        return conexion.channel().queue_declare(queue="certificados_dlq", passive=True).method.message_count
    finally:
        conexion.close()


def esperar(funcion, segundos=120):
    """Repite hasta obtener un resultado verdadero o agotar el tiempo."""
    limite = time.time() + segundos
    resultado = funcion()
    while not resultado and time.time() < limite:
        time.sleep(1)
        resultado = funcion()
    return resultado


with httpx.Client(timeout=30) as api:
    for url in (CURSOS, ESTUDIANTES, INSCRIPCIONES, "http://127.0.0.1:8004", CERTIFICADOS):
        try:
            api.get(f"{url}/health").raise_for_status()
        except httpx.HTTPError:
            sys.exit(f"Enciende primero el servicio {url}")

    workers = esperar(lambda: [w for w in api.get(f"{CERTIFICADOS}/workers").json() if w["conectado"]], 20)
    revisar("Al menos 2 workers conectados", len(workers) >= 2, workers)

    profe = api.get(f"{CURSOS}/instructores").json()[0]["id"]
    r = api.post(f"{CURSOS}/cursos", json={
        "titulo": "ZZ prueba de certificados", "descripcion": "Curso temporal para probar workers.",
        "precio": 100, "cupo_maximo": 10, "instructor_id": profe,
        "temas": [{"titulo": "Tema de prueba", "horas": 3}]})
    r.raise_for_status()
    curso = r.json()["id"]

    referencias, alumnos = [], []
    for _ in range(4):
        r = api.post(f"{ESTUDIANTES}/estudiantes", json={
            "nombre": "Alumno de Certificados", "email": f"cert-{uuid.uuid4().hex[:10]}@example.com"})
        r.raise_for_status()
        alumno = r.json()
        r = api.post(f"{INSCRIPCIONES}/inscripciones", json={
            "estudiante_id": alumno["id"], "curso_id": curso, "metodo_pago": "SIMULAR_APROBADO"})
        r.raise_for_status()
        referencias.append(r.json()["referencia"])
        alumnos.append(alumno)

    inicio = time.time()
    respuestas = [api.post(f"{INSCRIPCIONES}/inscripciones/{ref}/completar") for ref in referencias]
    tardanza = time.time() - inicio
    revisar("Completar no espera a los PDF", all(x.status_code == 202 for x in respuestas) and tardanza < 12,
            f"{tardanza:.1f} s")
    print("     Esperando a los workers (si había mensajes acumulados, tarda más)...")

    def certificado_de(ref):
        lista = api.get(f"{CERTIFICADOS}/certificados", params={"referencia": ref}).json()
        return lista[0] if lista and lista[0]["evento_publicado"] else None

    certificados = [esperar(lambda: certificado_de(ref), 180) for ref in referencias]
    revisar("Se generan los 4 certificados", all(certificados), certificados)
    if not all(certificados):
        sys.exit(1)
    usados = {c["worker"] for c in certificados}
    revisar("Los workers se reparten el trabajo", len(usados) >= 2, usados)

    codigo = certificados[0]["codigo"]
    r = api.get(f"{CERTIFICADOS}/certificados/{codigo}/pdf")
    revisar("Descarga un PDF", r.status_code == 200 and r.content.startswith(b"%PDF"), r.status_code)
    r = api.get(f"{CERTIFICADOS}/certificados/verificar/{codigo}")
    revisar("La firma digital es válida", r.json().get("valido") is True, r.text)
    r = api.get(f"{CERTIFICADOS}/certificados/verificar/no-existe")
    revisar("Código inexistente", r.status_code == 404, r.text)

    # Evento repetido: se vuelve a enviar el mismo curso completado
    repetido = f"REPETIDO-{uuid.uuid4().hex}"
    mensaje = {"evento_id": repetido, "tipo": "curso.completado", "datos": {
        "referencia": referencias[0],
        "estudiante": {k: alumnos[0][k] for k in ("id", "nombre", "email")},
        "curso": {"id": curso, "titulo": "ZZ prueba de certificados", "duracion_horas": 3, "instructor": "Prueba"}}}
    conexion = rabbit()
    conexion.channel().basic_publish(
        exchange="", routing_key="certificados_queue", body=json.dumps(mensaje),
        properties=pika.BasicProperties(message_id=repetido, delivery_mode=2))
    conexion.close()

    def logs(evento_id):
        return api.get(f"{CERTIFICADOS}/logs", params={"evento_id": evento_id}).json()

    registro = esperar(lambda: logs(repetido), 30)
    lista = api.get(f"{CERTIFICADOS}/certificados", params={"referencia": referencias[0]}).json()
    revisar("Un evento repetido no duplica el certificado",
            bool(registro) and registro[0]["accion"] == "DUPLICADO" and len(lista) == 1, registro)

    # Dead Letter Queue
    antes = en_dlq()
    for tipo in ("EXCEPCION_SIMULADA", "PAYLOAD_INVALIDO"):
        r = api.post(f"{CERTIFICADOS}/pruebas/mensaje-fallido", json={"tipo": tipo})
        revisar(f"Enviar fallo {tipo}", r.status_code == 202, r.text)
        evento = r.json()["evento_id"]
        registro = esperar(lambda: [x for x in logs(evento) if x["accion"] == "ENVIADO_DLQ"], 40)
        acciones = [x["accion"] for x in reversed(logs(evento))]
        revisar(f"{tipo}: 3 intentos y a la DLQ",
                bool(registro) and acciones == ["REINTENTO", "REINTENTO", "ENVIADO_DLQ"], acciones)
    revisar("certificados_dlq recibe 2 mensajes", esperar(lambda: en_dlq() - antes == 2, 10), en_dlq() - antes)
    vivos = [w for w in api.get(f"{CERTIFICADOS}/workers").json() if w["conectado"]]
    revisar("Los workers siguen activos tras los fallos", len(vivos) >= 2, vivos)

print(f"\n{'TODO CORRECTO' if fallos == 0 else f'{fallos} prueba(s) fallaron'}")
sys.exit(1 if fallos else 0)
