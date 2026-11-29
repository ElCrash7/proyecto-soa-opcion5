"""Prueba :8004. Con el servicio encendido: python pruebas/probar_pagos.py"""
import random
import sys
import uuid
from concurrent.futures import ThreadPoolExecutor

import httpx

fallos = 0


def revisar(nombre, respuesta, codigo, condicion=lambda datos: True):
    global fallos
    bien = respuesta.status_code == codigo and condicion(respuesta.json())
    print(f"[{'OK' if bien else 'FALLO'}] {nombre}")
    if not bien:
        fallos += 1
        print("        ", respuesta.status_code, respuesta.text)


def nueva_ref():
    return f"TEST-{uuid.uuid4().hex}"


with httpx.Client(base_url="http://127.0.0.1:8004", timeout=20) as api:
    revisar("Servicio encendido", api.get("/health"), 200)

    # IDs ficticios y aleatorios para no chocar con ejecuciones anteriores
    alumno = random.randint(100_000, 999_999)

    def cobro(ref, curso, metodo="SIMULAR_APROBADO", monto=199.99):
        return {"referencia": ref, "estudiante_id": alumno, "curso_id": curso,
                "monto": monto, "metodo_pago": metodo}

    def cobrar(datos):
        return api.post("/pagos", json=datos)

    ref = nueva_ref()
    datos = cobro(ref, 1)
    # La misma petición llega dos veces al mismo tiempo
    with ThreadPoolExecutor(2) as hilos:
        uno, dos = hilos.map(cobrar, [datos, datos])
    revisar("Pago aprobado", uno, 201, lambda d: d["estado"] == "APROBADO" and d["monto"] == 199.99)
    revisar("Petición doble no cobra dos veces", dos, 201, lambda d: d["id"] == uno.json().get("id"))
    revisar("Misma referencia con otro monto", cobrar(cobro(ref, 1, monto=1)), 409)
    revisar("No paga dos veces el mismo curso", cobrar(cobro(nueva_ref(), 1)), 409)
    revisar("Consultar pago", api.get(f"/pagos/{ref}"), 200, lambda d: d["estado"] == "APROBADO")

    rechazado = cobro(nueva_ref(), 2, "SIMULAR_RECHAZO")
    revisar("Pago rechazado", cobrar(rechazado), 402, lambda d: d["estado"] == "RECHAZADO")
    revisar("Repetir el rechazo", cobrar(rechazado), 402, lambda d: d["estado"] == "RECHAZADO")
    revisar("No reembolsa un rechazado",
            api.patch(f"/pagos/{rechazado['referencia']}/reembolsar"), 409)

    for intento in (1, 2):
        revisar(f"Reembolso, intento {intento}", api.patch(f"/pagos/{ref}/reembolsar"), 200,
                lambda d: d["estado"] == "REEMBOLSADO")
    revisar("No reutiliza un pago reembolsado", cobrar(datos), 409)

    revisar("Monto en cero", cobrar(cobro(nueva_ref(), 3, monto=0)), 422)
    revisar("Método no válido", cobrar(cobro(nueva_ref(), 3, "OTRO")), 422)
    revisar("Pago inexistente", api.get("/pagos/NO-EXISTE-0000"), 404)

print(f"\n{'TODO CORRECTO' if fallos == 0 else f'{fallos} prueba(s) fallaron'}")
sys.exit(1 if fallos else 0)
