"""Prueba :8001. Con el servicio encendido: python pruebas/probar_cursos.py

Crea un curso de prueba en cursos.db y prueba el ciclo de reservas.
"""
import sys
import uuid
from concurrent.futures import ThreadPoolExecutor

import httpx

URL = "http://127.0.0.1:8001"
fallos = 0


def revisar(nombre, condicion, detalle=""):
    global fallos
    print(f"[{'OK' if condicion else 'FALLO'}] {nombre}")
    if not condicion:
        fallos += 1
        print("        ", detalle)


with httpx.Client(base_url=URL, timeout=20) as api:
    r = api.get("/health")
    revisar("Servicio encendido", r.status_code == 200, r.text)
    revisar("Catálogo con datos semilla", len(api.get("/cursos").json()) >= 3)

    profe = api.get("/instructores").json()[0]["id"]
    r = api.post("/cursos", json={
        "titulo": "Curso temporal de prueba", "descripcion": "Se usa solo para pruebas.",
        "precio": 199.99, "cupo_maximo": 1, "instructor_id": profe,
        "temas": [{"titulo": "Tema de prueba", "horas": 2}],
    })
    revisar("Crear curso (201)", r.status_code == 201, r.text)
    if r.status_code != 201:
        sys.exit(1)
    curso = r.json()["id"]
    revisar("Precio exacto", r.json()["precio"] == 199.99, r.text)

    def reservar(ref, alumno):
        return api.post(f"/cursos/{curso}/reservas", json={"referencia": ref, "estudiante_id": alumno})

    def ver():
        return api.get(f"/cursos/{curso}").json()

    # Dos alumnos compiten por el último lugar
    refs = [f"TEST-{uuid.uuid4().hex}" for _ in range(2)]
    with ThreadPoolExecutor(2) as hilos:
        respuestas = list(hilos.map(reservar, refs, [101, 102]))
    codigos = sorted(x.status_code for x in respuestas)
    revisar("Solo uno gana el último lugar", codigos == [201, 409], codigos)
    indice = 0 if respuestas[0].status_code == 201 else 1
    ref, alumno = refs[indice], 101 + indice
    revisar("Curso AGOTADO", ver()["estado"] == "AGOTADO", ver())

    r = reservar(ref, alumno)
    revisar("Reintento no ocupa otro lugar", r.status_code == 201 and ver()["lugares_ocupados"] == 1, r.text)
    revisar("No inactiva un curso ocupado", api.delete(f"/cursos/{curso}").status_code == 409)

    for intento in (1, 2):
        r = api.patch(f"/reservas/{ref}/liberar")
        revisar(f"Rollback, intento {intento}", r.status_code == 200 and r.json()["estado"] == "LIBERADA", r.text)
    revisar("Regresa a DISPONIBLE", ver()["estado"] == "DISPONIBLE" and ver()["lugares_ocupados"] == 0, ver())
    revisar("No confirma una liberada", api.patch(f"/reservas/{ref}/confirmar").status_code == 409)
    revisar("No reutiliza referencia liberada", reservar(ref, alumno).status_code == 409)

    nueva = f"TEST-{uuid.uuid4().hex}"
    revisar("Nueva reserva tras rollback", reservar(nueva, alumno).status_code == 201)
    api.patch(f"/cursos/{curso}", json={"cupo_maximo": 2})
    r = reservar(f"TEST-{uuid.uuid4().hex}", alumno)
    revisar("Mismo alumno no reserva dos veces", r.status_code == 409 and ver()["lugares_ocupados"] == 1, r.text)
    r = api.patch(f"/reservas/{nueva}/confirmar")
    revisar("Confirmar reserva", r.status_code == 200 and r.json()["estado"] == "CONFIRMADA", r.text)
    revisar("No libera una confirmada", api.patch(f"/reservas/{nueva}/liberar").status_code == 409)
    revisar("Curso inexistente (404)", api.get("/cursos/999999").status_code == 404)

    # El curso temporal tiene una reserva confirmada y no se puede inactivar: se renombra
    api.patch(f"/cursos/{curso}", json={"titulo": "ZZ curso de prueba"})

print(f"\n{'TODO CORRECTO' if fallos == 0 else f'{fallos} prueba(s) fallaron'}")
sys.exit(1 if fallos else 0)
