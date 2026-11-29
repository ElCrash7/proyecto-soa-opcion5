"""Servicio de Pagos (:8004). Pasarela SIMULADA: no mueve dinero real."""
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Response, status
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from database import Base, engine, get_db
from models import Pago
from schemas import PagoCreate, PagoOut, SaludOut


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
    yield


app = FastAPI(
    title="Servicio de Pagos",
    version="1.0.0",
    description="Pasarela de pago simulada para las inscripciones. Base de datos propia: pagos.db.",
    openapi_tags=[
        {"name": "Pagos", "description": "Cobros y reembolsos simulados."},
        {"name": "Salud", "description": "Estado del servicio."},
    ],
    lifespan=lifespan,
)


def buscar_pago(db: Session, referencia: str) -> Pago | None:
    return db.scalar(select(Pago).where(Pago.referencia == referencia))


def exigir_pago(db: Session, referencia: str) -> Pago:
    pago = buscar_pago(db, referencia)
    if not pago:
        raise HTTPException(status_code=404, detail="Pago no encontrado")
    return pago


def responder(pago: Pago, response: Response) -> Pago:
    """201 si el cobro se aprobó; 402 si fue rechazado."""
    if pago.estado == "RECHAZADO":
        response.status_code = status.HTTP_402_PAYMENT_REQUIRED
    return pago


def responder_repetido(pago: Pago, datos: PagoCreate, response: Response) -> Pago:
    """Una referencia repetida devuelve el resultado original, sin cobrar otra vez."""
    original = (pago.estudiante_id, pago.curso_id, pago.monto_centavos, pago.metodo_pago)
    recibido = (datos.estudiante_id, datos.curso_id, int(datos.monto * 100), datos.metodo_pago)
    if original != recibido:
        raise HTTPException(status_code=409, detail="La referencia ya se usó con otros datos")
    if pago.estado == "REEMBOLSADO":
        raise HTTPException(status_code=409, detail="Ese pago ya fue reembolsado; usa una referencia nueva")
    return responder(pago, response)


@app.get("/health", response_model=SaludOut, tags=["Salud"], summary="Verificar el servicio",
         description="Permite comprobar que el servicio está encendido.")
def salud():
    return {"servicio": "pagos", "estado": "ok"}


@app.post("/pagos", status_code=status.HTTP_201_CREATED, response_model=PagoOut, tags=["Pagos"],
          summary="Procesar un cobro simulado",
          description="Registra el cobro como APROBADO (201) o RECHAZADO (402) según metodo_pago.",
          responses={402: {"model": PagoOut, "description": "Pago rechazado."},
                     409: {"description": "Referencia no válida o curso ya pagado."}})
def procesar_pago(datos: PagoCreate, response: Response, db: Session = Depends(get_db)):
    existente = buscar_pago(db, datos.referencia)
    if existente:
        return responder_repetido(existente, datos, response)

    pago = Pago(
        referencia=datos.referencia,
        estudiante_id=datos.estudiante_id,
        curso_id=datos.curso_id,
        monto_centavos=int(datos.monto * 100),
        metodo_pago=datos.metodo_pago,
        estado="APROBADO" if datos.metodo_pago == "SIMULAR_APROBADO" else "RECHAZADO",
    )
    db.add(pago)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        # Otra petición con la misma referencia pudo guardarse primero
        existente = buscar_pago(db, datos.referencia)
        if existente:
            return responder_repetido(existente, datos, response)
        raise HTTPException(status_code=409, detail="Ya existe un pago aprobado de este curso para el estudiante")
    return responder(pago, response)


@app.get("/pagos", response_model=list[PagoOut], tags=["Pagos"], summary="Listar pagos",
         description="Historial de pagos, del más reciente al más antiguo.")
def listar_pagos(db: Session = Depends(get_db)):
    return db.scalars(select(Pago).order_by(Pago.id.desc())).all()


@app.get("/pagos/{referencia}", response_model=PagoOut, tags=["Pagos"], summary="Consultar un pago",
         description="Permite saber qué pasó con un cobro, por ejemplo si se perdió la respuesta.",
         responses={404: {"description": "Pago no encontrado."}})
def obtener_pago(referencia: str, db: Session = Depends(get_db)):
    return exigir_pago(db, referencia)


@app.patch("/pagos/{referencia}/reembolsar", response_model=PagoOut, tags=["Pagos"],
           summary="Reembolsar un pago (compensación)",
           description="Se usa si el cobro se aprobó pero la inscripción no pudo terminar. Repetirlo no reembolsa dos veces.",
           responses={404: {"description": "Pago no encontrado."},
                      409: {"description": "El pago fue rechazado: no hay nada que reembolsar."}})
def reembolsar_pago(referencia: str, db: Session = Depends(get_db)):
    db.execute(
        update(Pago)
        .where(Pago.referencia == referencia, Pago.estado == "APROBADO")
        .values(estado="REEMBOLSADO")
        .execution_options(synchronize_session=False)
    )
    db.commit()
    pago = exigir_pago(db, referencia)
    if pago.estado == "RECHAZADO":
        raise HTTPException(status_code=409, detail="El pago fue rechazado; no hay nada que reembolsar")
    return pago
