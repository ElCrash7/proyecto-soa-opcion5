"""Prueba :8002. Con el servicio encendido: python pruebas/probar_estudiantes.py"""
import sys
import uuid

import httpx

fallos = 0


def revisar(nombre, respuesta, codigo, condicion=lambda datos: True):
    global fallos
    bien = respuesta.status_code == codigo and condicion(respuesta.json() if respuesta.content else None)
    print(f"[{'OK' if bien else 'FALLO'}] {nombre}")
    if not bien:
        fallos += 1
        print("        ", respuesta.status_code, respuesta.text)


with httpx.Client(base_url="http://127.0.0.1:8002", timeout=20) as api:
    revisar("Servicio encendido", api.get("/health"), 200)
    revisar("Datos semilla", api.get("/estudiantes"), 200, lambda d: len(d) >= 3)

    email = f"prueba-{uuid.uuid4().hex[:10]}@example.com"
    nuevo = {"nombre": "Estudiante de Prueba", "email": email}
    r = api.post("/estudiantes", json=nuevo)
    revisar("Registrar estudiante", r, 201, lambda d: d["activo"])
    if r.status_code != 201:
        sys.exit(1)
    ruta = f"/estudiantes/{r.json()['id']}"

    revisar("Email duplicado", api.post("/estudiantes", json=nuevo), 409)
    revisar("Email no válido", api.post("/estudiantes", json={**nuevo, "email": "mal"}), 422)
    revisar("Consultar estudiante", api.get(ruta), 200, lambda d: d["email"] == email)
    revisar("Editar nombre", api.patch(ruta, json={"nombre": "Nombre Editado"}), 200,
            lambda d: d["nombre"] == "Nombre Editado")
    revisar("Avance 50%", api.patch(f"{ruta}/avance/1", json={"porcentaje": 50}), 200,
            lambda d: not d["completado"] and d["fecha_completado"] is None)
    r = api.patch(f"{ruta}/avance/1", json={"porcentaje": 100})
    revisar("Curso completado", r, 200, lambda d: d["completado"] and d["fecha_completado"])
    fecha = r.json().get("fecha_completado")
    revisar("Repetir 100% conserva la fecha", api.patch(f"{ruta}/avance/1", json={"porcentaje": 100}), 200,
            lambda d: d["fecha_completado"] == fecha)
    revisar("No retrocede un curso completado", api.patch(f"{ruta}/avance/1", json={"porcentaje": 80}), 409)
    revisar("Consultar avance", api.get(f"{ruta}/avance"), 200,
            lambda d: len(d) == 1 and d[0]["porcentaje"] == 100)
    revisar("Avance mayor a 100", api.patch(f"{ruta}/avance/2", json={"porcentaje": 101}), 422)
    revisar("Inactivar", api.delete(ruta), 204)
    revisar("Queda inactivo", api.get(ruta), 200, lambda d: not d["activo"])
    revisar("Inactivo no registra avance", api.patch(f"{ruta}/avance/2", json={"porcentaje": 10}), 409)
    revisar("Estudiante inexistente", api.get("/estudiantes/999999"), 404)

print(f"\n{'TODO CORRECTO' if fallos == 0 else f'{fallos} prueba(s) fallaron'}")
sys.exit(1 if fallos else 0)
