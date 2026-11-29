"""Servicio de Inscripciones (:8003). Orquestador con transacciones compensatorias."""
import os
import threading
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from database import Base, engine, get_db
from models import EventoPendiente, Inscripcion
from rabbitmq_publisher import ciclo_publicador, despertar, nuevo_evento
from schemas import ErrorInscripcionOut, EventoOut, InscripcionCreate, InscripcionOut, SaludOut

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

# En tu compu se usan estos valores; en el despliegue se cambian con variables de entorno
CURSOS_URL = os.getenv("CURSOS_URL", "http://127.0.0.1:8001")
ESTUDIANTES_URL = os.getenv("ESTUDIANTES_URL", "http://127.0.0.1:8002")
PAGOS_URL = os.getenv("PAGOS_URL", "http://127.0.0.1:8004")


class FalloServicio(Exception):
    """Un servicio no respondió bien. 'incierto' = no sabemos si alcanzó a hacer la operación."""

    def __init__(self, servicio: str, incierto: bool):
        super().__init__(f"El servicio de {servicio} no está disponible")
        self.incierto = incierto


def llamar(metodo: str, url: str, servicio: str, **kwargs) -> httpx.Response:
    try:
        respuesta = httpx.request(metodo, url, timeout=5, **kwargs)
    except (httpx.ConnectError, httpx.ConnectTimeout):
        raise FalloServicio(servicio, incierto=False)  # la petición no llegó
    except httpx.RequestError:
        raise FalloServicio(servicio, incierto=True)  # pudo llegar y perderse la respuesta
    if respuesta.status_code >= 500:
        raise FalloServicio(servicio, incierto=True)
    return respuesta


def consultar(url: str, servicio: str, no_existe: str) -> dict:
    """Validación de solo lectura: todavía no hay nada que revertir."""
    try:
        respuesta = llamar("GET", url, servicio)
    except FalloServicio as error:
        raise HTTPException(status_code=503, detail=str(error))
    if respuesta.status_code == 404:
        raise HTTPException(status_code=404, detail=no_existe)
    if respuesta.status_code != 200:
        raise HTTPException(status_code=503, detail=f"Respuesta inesperada del servicio de {servicio}")
    return respuesta.json()


def intentar(metodo: str, url: str, servicio: str) -> int | None:
    """Para compensar: devuelve el código HTTP, o None si el servicio falló."""
    try:
        return llamar(metodo, url, servicio).status_code
    except FalloServicio:
        return None


def compensar(referencia: str, lugar: bool = True, cobro: bool = True, incierto: bool = False) -> bool:
    """Deshace solo lo que pudo haberse hecho. True si todo quedó resuelto.

    lugar / cobro indican qué hay que deshacer. Un 404 significa "no había nada",
    pero si el resultado era incierto la operación podría registrarse tarde,
    así que se deja pendiente de revisar.
    """
    sin_nada = set() if incierto else {404}

    if lugar:
        codigo = intentar("PATCH", f"{CURSOS_URL}/reservas/{referencia}/liberar", "cursos")
        if codigo != 200 and codigo not in sin_nada:
            return False  # sin liberar el lugar no se reembolsa

    if cobro:
        # 409 al reembolsar = el pago fue rechazado, no se cobró nada
        codigo = intentar("PATCH", f"{PAGOS_URL}/pagos/{referencia}/reembolsar", "pagos")
        if codigo not in {200, 409} | sin_nada:
            return False

    return True


def guardar_estado(db: Session, inscripcion: Inscripcion, estado: str, detalle: str | None = None) -> None:
    inscripcion.estado = estado
    inscripcion.detalle = detalle
    db.commit()


def abortar(db: Session, inscripcion: Inscripcion, codigo: int, mensaje: str,
            estado_final: str = "CANCELADA", **que_deshacer):
    """Rollback distribuido y respuesta de error."""
    resuelto = compensar(inscripcion.referencia, **que_deshacer)
    estado = estado_final if resuelto else "REVERSION_PENDIENTE"
    guardar_estado(db, inscripcion, estado, mensaje)
    raise HTTPException(status_code=codigo, detail={
        "mensaje": mensaje, "referencia": inscripcion.referencia, "estado": estado,
    })


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
    # El publicador corre en otro hilo: la API no espera a RabbitMQ
    detener = threading.Event()
    hilo = threading.Thread(target=ciclo_publicador, args=(detener,), daemon=True)
    hilo.start()
    yield
    detener.set()
    despertar.set()
    hilo.join(timeout=5)


app = FastAPI(
    title="Servicio de Inscripciones (Orquestador)",
    version="1.1.0",
    description="Valida curso (:8001) y estudiante (:8002), bloquea el lugar, cobra (:8004) y "
                "confirma. Si algo falla, revierte. Publica eventos en RabbitMQ. "
                "Base de datos propia: inscripciones.db.",
    openapi_tags=[
        {"name": "Inscripciones", "description": "Matrículas y transacciones compensatorias."},
        {"name": "Eventos", "description": "Finalización de cursos y eventos para RabbitMQ."},
        {"name": "Salud", "description": "Estado del servicio."},
    ],
    lifespan=lifespan,
)

# CORS: orígenes web que pueden llamar a esta API (en Render se define FRONTEND_ORIGINS)
ORIGENES = os.getenv("FRONTEND_ORIGINS", "http://localhost:5500,http://127.0.0.1:5500")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip().rstrip("/") for o in ORIGENES.split(",") if o.strip()],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health", response_model=SaludOut, tags=["Salud"], summary="Verificar el servicio",
         description="Permite comprobar que el servicio está encendido.")
def salud():
    return {"servicio": "inscripciones", "estado": "ok"}


ERROR = {"model": ErrorInscripcionOut}


@app.post("/inscripciones", status_code=status.HTTP_201_CREATED, response_model=InscripcionOut,
          tags=["Inscripciones"], summary="Inscribir a un estudiante (orquestación)",
          description="1) Valida curso y estudiante. 2) Bloquea un lugar. 3) Cobra el precio del curso. "
                      "4) Confirma el lugar. Si falla un paso, ejecuta la compensación.",
          responses={402: {**ERROR, "description": "Pago rechazado; se libera el lugar."},
                     404: {"description": "Curso o estudiante no encontrado."},
                     409: {"description": "Curso no disponible, estudiante inactivo o ya inscrito."},
                     503: {"description": "Un servicio falló. Se revierte lo que se haya hecho."}})
def inscribir(datos: InscripcionCreate, db: Session = Depends(get_db)):
    # 1. Validaciones (sin modificar nada)
    curso = consultar(f"{CURSOS_URL}/cursos/{datos.curso_id}", "cursos", "El curso no existe")
    estudiante = consultar(f"{ESTUDIANTES_URL}/estudiantes/{datos.estudiante_id}",
                           "estudiantes", "El estudiante no existe")
    if not estudiante["activo"]:
        raise HTTPException(status_code=409, detail="El estudiante está inactivo")
    if curso["estado"] != "DISPONIBLE":
        raise HTTPException(status_code=409, detail=f"El curso está {curso['estado']}")

    # 2. Se guarda ANTES de modificar otros servicios, para no perder el rastro
    inscripcion = Inscripcion(
        referencia=f"INS-{uuid.uuid4().hex}",
        estudiante_id=datos.estudiante_id,
        curso_id=datos.curso_id,
        monto_centavos=round(curso["precio"] * 100),
    )
    db.add(inscripcion)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="El estudiante ya tiene una inscripción vigente o en proceso en este curso")

    referencia = inscripcion.referencia

    # 3. Bloquear el lugar
    try:
        reserva = llamar("POST", f"{CURSOS_URL}/cursos/{datos.curso_id}/reservas", "cursos",
                         json={"referencia": referencia, "estudiante_id": datos.estudiante_id})
    except FalloServicio as error:
        abortar(db, inscripcion, 503, str(error),
                lugar=error.incierto, cobro=False, incierto=error.incierto)
    if reserva.status_code != 201:
        abortar(db, inscripcion, 409, "No se pudo bloquear un lugar en el curso", lugar=False, cobro=False)

    # 4. Cobrar
    try:
        pago = llamar("POST", f"{PAGOS_URL}/pagos", "pagos", json={
            "referencia": referencia,
            "estudiante_id": datos.estudiante_id,
            "curso_id": datos.curso_id,
            "monto": curso["precio"],
            "metodo_pago": datos.metodo_pago,
        })
    except FalloServicio as error:
        abortar(db, inscripcion, 503, str(error), cobro=error.incierto, incierto=error.incierto)
    if pago.status_code == 402:
        abortar(db, inscripcion, 402, "El pago fue rechazado", estado_final="RECHAZADA", cobro=False)
    if pago.status_code != 201:
        abortar(db, inscripcion, 409, "No se pudo procesar el pago", cobro=False)

    # 5. Confirmar el lugar
    confirmacion = intentar("PATCH", f"{CURSOS_URL}/reservas/{referencia}/confirmar", "cursos")
    if confirmacion != 200:
        abortar(db, inscripcion, 503, "No se pudo confirmar el lugar")

    # El estado y el evento se guardan juntos, en el mismo commit
    db.add(nuevo_evento("inscripcion.confirmada", referencia, curso, estudiante))
    guardar_estado(db, inscripcion, "CONFIRMADA")
    despertar.set()
    return inscripcion


@app.get("/inscripciones", response_model=list[InscripcionOut], tags=["Inscripciones"],
         summary="Listar inscripciones", description="De la más reciente a la más antigua.")
def listar_inscripciones(db: Session = Depends(get_db)):
    return db.scalars(select(Inscripcion).order_by(Inscripcion.id.desc())).all()


def exigir_inscripcion(db: Session, referencia: str) -> Inscripcion:
    inscripcion = db.scalar(select(Inscripcion).where(Inscripcion.referencia == referencia))
    if not inscripcion:
        raise HTTPException(status_code=404, detail="Inscripción no encontrada")
    return inscripcion


@app.get("/inscripciones/{referencia}", response_model=InscripcionOut, tags=["Inscripciones"],
         summary="Consultar una inscripción", description="Busca por referencia.",
         responses={404: {"description": "Inscripción no encontrada."}})
def obtener_inscripcion(referencia: str, db: Session = Depends(get_db)):
    return exigir_inscripcion(db, referencia)


@app.post("/inscripciones/{referencia}/revertir", response_model=InscripcionOut, tags=["Inscripciones"],
          summary="Reintentar una reversión pendiente",
          description="Para REVERSION_PENDIENTE, o PENDIENTE con más de 1 minuto (proceso interrumpido). "
                      "Úsalo cuando los servicios estén encendidos. Si el lugar ya quedó confirmado y "
                      "pagado, la inscripción pasa a CONFIRMADA.",
          responses={404: {"description": "Inscripción no encontrada."},
                     409: {"description": "La inscripción no requiere reversión."},
                     503: {"description": "Aún no se puede completar la reversión."}})
def revertir(referencia: str, db: Session = Depends(get_db)):
    inscripcion = exigir_inscripcion(db, referencia)
    creada = inscripcion.creada_en.replace(tzinfo=timezone.utc)
    atorada = (inscripcion.estado == "PENDIENTE"
               and datetime.now(timezone.utc) - creada > timedelta(minutes=1))
    if inscripcion.estado != "REVERSION_PENDIENTE" and not atorada:
        raise HTTPException(status_code=409, detail="La inscripción no requiere reversión")

    if compensar(referencia):
        guardar_estado(db, inscripcion, "CANCELADA", "Reversión completada")
        return inscripcion

    # ¿La confirmación sí se había aplicado? Solo es válida si además el pago sigue aprobado
    try:
        reserva = llamar("GET", f"{CURSOS_URL}/reservas/{referencia}", "cursos")
        pago = llamar("GET", f"{PAGOS_URL}/pagos/{referencia}", "pagos")
        if (reserva.status_code == 200 and reserva.json()["estado"] == "CONFIRMADA"
                and pago.status_code == 200 and pago.json()["estado"] == "APROBADO"):
            curso = llamar("GET", f"{CURSOS_URL}/cursos/{inscripcion.curso_id}", "cursos")
            estudiante = llamar("GET", f"{ESTUDIANTES_URL}/estudiantes/{inscripcion.estudiante_id}", "estudiantes")
            if curso.status_code == 200 and estudiante.status_code == 200:
                db.add(nuevo_evento("inscripcion.confirmada", referencia, curso.json(), estudiante.json()))
                guardar_estado(db, inscripcion, "CONFIRMADA")
                despertar.set()
                return inscripcion
    except FalloServicio:
        pass
    raise HTTPException(status_code=503, detail="Aún no se puede completar la reversión; intenta más tarde")


# ---------- Eventos ----------

def buscar_evento(db: Session, referencia: str, tipo: str) -> EventoPendiente | None:
    return db.scalar(select(EventoPendiente).where(
        EventoPendiente.referencia == referencia, EventoPendiente.tipo == tipo))


@app.post("/inscripciones/{referencia}/completar", status_code=status.HTTP_202_ACCEPTED,
          response_model=EventoOut, tags=["Eventos"], summary="Completar un curso",
          description="Registra avance 100 en :8002 y deja el evento curso.completado para RabbitMQ. "
                      "No espera a que se genere el certificado. Repetirlo no crea otro evento.",
          responses={404: {"description": "Inscripción, curso o estudiante no encontrado."},
                     409: {"description": "La inscripción no está confirmada o el estudiante está inactivo."},
                     503: {"description": "Un servicio no está disponible."}})
def completar_curso(referencia: str, db: Session = Depends(get_db)):
    inscripcion = exigir_inscripcion(db, referencia)
    if inscripcion.estado != "CONFIRMADA":
        raise HTTPException(status_code=409, detail="Solo se puede completar una inscripción CONFIRMADA")

    existente = buscar_evento(db, referencia, "curso.completado")
    if existente:
        return existente

    curso = consultar(f"{CURSOS_URL}/cursos/{inscripcion.curso_id}", "cursos", "El curso no existe")
    estudiante = consultar(f"{ESTUDIANTES_URL}/estudiantes/{inscripcion.estudiante_id}",
                           "estudiantes", "El estudiante no existe")
    try:
        avance = llamar(
            "PATCH",
            f"{ESTUDIANTES_URL}/estudiantes/{inscripcion.estudiante_id}/avance/{inscripcion.curso_id}",
            "estudiantes", json={"porcentaje": 100})
    except FalloServicio as error:
        raise HTTPException(status_code=503, detail=str(error))
    if avance.status_code == 409:
        raise HTTPException(status_code=409, detail="El estudiante está inactivo")
    if avance.status_code != 200:
        raise HTTPException(status_code=503, detail="No se pudo registrar el avance")

    evento = nuevo_evento("curso.completado", referencia, curso, estudiante)
    db.add(evento)
    try:
        db.commit()
    except IntegrityError:  # otra petición lo creó al mismo tiempo
        db.rollback()
        return buscar_evento(db, referencia, "curso.completado")
    despertar.set()
    return evento


@app.get("/eventos", response_model=list[EventoOut], tags=["Eventos"], summary="Ver los eventos",
         description="Muestra qué eventos ya se publicaron y cuáles siguen pendientes (últimos 100).")
def listar_eventos(db: Session = Depends(get_db)):
    return db.scalars(select(EventoPendiente).order_by(EventoPendiente.id.desc()).limit(100)).all()
