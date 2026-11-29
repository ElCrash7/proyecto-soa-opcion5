"""Prueba el flujo HTTP completo. Requiere encendidos :8001, :8002, :8003 y :8004."""
import sys
import uuid

import httpx

CURSOS, ESTUDIANTES = "http://127.0.0.1:8001", "http://127.0.0.1:8002"
INSCRIPCIONES, PAGOS = "http://127.0.0.1:8003", "http://127.0.0.1:8004"
fallos = 0


def revisar(nombre, condicion, detalle=""):
    global fallos
    print(f"[{'OK' if condicion else 'FALLO'}] {nombre}")
    if not condicion:
        fallos += 1
        print("        ", detalle)


with httpx.Client(timeout=30) as api:
    for url in (CURSOS, ESTUDIANTES, INSCRIPCIONES, PAGOS):
        try:
            api.get(f"{url}/health").raise_for_status()
        except httpx.HTTPError:
            sys.exit(f"Enciende primero el servicio {url}")

    def estudiante():
        r = api.post(f"{ESTUDIANTES}/estudiantes", json={
            "nombre": "Alumno de Prueba", "email": f"prueba-{uuid.uuid4().hex[:10]}@example.com"})
        r.raise_for_status()
        return r.json()["id"]

    ana, beto = estudiante(), estudiante()
    profe = api.get(f"{CURSOS}/instructores").json()[0]["id"]
    r = api.post(f"{CURSOS}/cursos", json={
        "titulo": "ZZ prueba del orquestador", "descripcion": "Curso de un lugar para pruebas.",
        "precio": 199.99, "cupo_maximo": 1, "instructor_id": profe,
        "temas": [{"titulo": "Tema de prueba", "horas": 1}]})
    r.raise_for_status()
    curso = r.json()["id"]

    def inscribir(alumno, metodo="SIMULAR_APROBADO", curso_id=curso):
        return api.post(f"{INSCRIPCIONES}/inscripciones", json={
            "estudiante_id": alumno, "curso_id": curso_id, "metodo_pago": metodo})

    def ver_curso():
        return api.get(f"{CURSOS}/cursos/{curso}").json()

    # Rollback: pago rechazado
    r = inscribir(ana, "SIMULAR_RECHAZO")
    revisar("Pago rechazado responde 402", r.status_code == 402, r.text)
    if r.status_code != 402:
        sys.exit(1)
    ref = r.json()["detail"]["referencia"]
    revisar("Inscripción RECHAZADA", r.json()["detail"]["estado"] == "RECHAZADA", r.text)
    reserva = api.get(f"{CURSOS}/reservas/{ref}").json()
    revisar("Reserva LIBERADA", reserva.get("estado") == "LIBERADA", reserva)
    revisar("Curso regresa a DISPONIBLE",
            ver_curso()["estado"] == "DISPONIBLE" and ver_curso()["lugares_ocupados"] == 0, ver_curso())

    # Flujo feliz
    r = inscribir(ana)
    revisar("Flujo feliz responde 201", r.status_code == 201, r.text)
    if r.status_code != 201:
        sys.exit(1)
    ref = r.json()["referencia"]
    revisar("Inscripción CONFIRMADA", r.json()["estado"] == "CONFIRMADA", r.text)
    pago = api.get(f"{PAGOS}/pagos/{ref}").json()
    revisar("Cobra el precio del curso", pago.get("estado") == "APROBADO" and pago.get("monto") == 199.99, pago)
    reserva = api.get(f"{CURSOS}/reservas/{ref}").json()
    revisar("Reserva CONFIRMADA", reserva.get("estado") == "CONFIRMADA", reserva)
    revisar("Curso AGOTADO", ver_curso()["estado"] == "AGOTADO", ver_curso())

    # Validaciones
    revisar("Curso agotado", inscribir(beto).status_code == 409)
    revisar("Curso inexistente", inscribir(ana, curso_id=999999).status_code == 404)
    revisar("Estudiante inexistente", inscribir(999999).status_code == 404)
    api.patch(f"{CURSOS}/cursos/{curso}", json={"cupo_maximo": 2}).raise_for_status()
    revisar("No se inscribe dos veces", inscribir(ana).status_code == 409)
    api.delete(f"{ESTUDIANTES}/estudiantes/{beto}").raise_for_status()
    revisar("Estudiante inactivo", inscribir(beto).status_code == 409)
    revisar("Las validaciones no ocupan lugares", ver_curso()["lugares_ocupados"] == 1, ver_curso())
    r = api.post(f"{INSCRIPCIONES}/inscripciones/{ref}/revertir")
    revisar("No revierte una confirmada", r.status_code == 409, r.text)

print(f"\n{'TODO CORRECTO' if fallos == 0 else f'{fallos} prueba(s) fallaron'}")
sys.exit(1 if fallos else 0)
