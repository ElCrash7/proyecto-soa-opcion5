"""Servicio de Cursos y Contenidos (:8001)."""
import os
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from database import Base, SessionLocal, engine, get_db
from models import Curso, Instructor, Reserva, Tema
from schemas import (
    CursoCreate,
    CursoOut,
    CursoUpdate,
    InstructorCreate,
    InstructorOut,
    ReservaCreate,
    ReservaOut,
    SaludOut,
)


def cargar_datos_semilla() -> None:
    """Inserta datos ficticios solo si la base está vacía."""
    with SessionLocal() as db:
        if db.scalar(select(Instructor.id).limit(1)):
            return
        ana = Instructor(nombre="Ana Torres", email="ana.torres@example.com")
        luis = Instructor(nombre="Luis Méndez", email="luis.mendez@example.com")
        db.add_all([
            Curso(
                titulo="Python desde cero",
                descripcion="Fundamentos de programación con Python.",
                precio_centavos=29900, cupo_maximo=30, instructor=ana,
                temas=[Tema(titulo="Sintaxis básica", horas=4), Tema(titulo="Funciones", horas=4)],
            ),
            Curso(
                titulo="Microservicios con FastAPI",
                descripcion="Arquitectura SOA con FastAPI y RabbitMQ.",
                precio_centavos=49900, cupo_maximo=25, instructor=luis,
                temas=[Tema(titulo="API REST", horas=6), Tema(titulo="Mensajería", horas=6)],
            ),
            Curso(
                titulo="Taller intensivo de SOA",
                descripcion="Curso con un solo lugar, ideal para probar el rollback.",
                precio_centavos=19900, cupo_maximo=1, instructor=luis,
                temas=[Tema(titulo="Transacciones compensatorias", horas=3)],
            ),
        ])
        db.commit()


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
    cargar_datos_semilla()
    yield


app = FastAPI(
    title="Servicio de Cursos y Contenidos",
    version="1.0.0",
    description="Catálogo de cursos, instructores, precios y reserva de lugares. Base de datos propia: cursos.db.",
    openapi_tags=[
        {"name": "Cursos", "description": "Catálogo de cursos y temarios."},
        {"name": "Instructores", "description": "Instructores de la plataforma."},
        {"name": "Reservas", "description": "Bloqueo, confirmación y liberación de lugares (usado por el orquestador)."},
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


def buscar_curso(db: Session, curso_id: int) -> Curso:
    curso = db.get(Curso, curso_id)
    if not curso:
        raise HTTPException(status_code=404, detail="Curso no encontrado")
    return curso


def buscar_reserva(db: Session, referencia: str) -> Reserva | None:
    return db.scalar(select(Reserva).where(Reserva.referencia == referencia))


def exigir_reserva(db: Session, referencia: str) -> Reserva:
    reserva = buscar_reserva(db, referencia)
    if not reserva:
        raise HTTPException(status_code=404, detail="Reserva no encontrada")
    return reserva


def validar_repetida(reserva: Reserva, curso_id: int, estudiante_id: int) -> Reserva:
    """Una referencia repetida solo es válida si es exactamente la misma operación y sigue vigente."""
    if reserva.curso_id != curso_id or reserva.estudiante_id != estudiante_id:
        raise HTTPException(status_code=409, detail="La referencia ya se usó en otra reserva")
    if reserva.estado == "LIBERADA":
        raise HTTPException(status_code=409, detail="La reserva ya fue liberada; usa una referencia nueva")
    return reserva


# ---------- Salud ----------

@app.get("/health", response_model=SaludOut, tags=["Salud"], summary="Verificar el servicio",
         description="Permite comprobar que el servicio está encendido.")
def salud():
    return {"servicio": "cursos", "estado": "ok"}


# ---------- Instructores ----------

@app.post("/instructores", status_code=status.HTTP_201_CREATED, response_model=InstructorOut,
          tags=["Instructores"], summary="Registrar un instructor",
          description="Registra un instructor. El correo debe ser único.",
          responses={409: {"description": "El correo ya está registrado."}})
def crear_instructor(datos: InstructorCreate, db: Session = Depends(get_db)):
    instructor = Instructor(nombre=datos.nombre, email=datos.email.lower())
    db.add(instructor)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="El correo ya está registrado")
    return instructor


@app.get("/instructores", response_model=list[InstructorOut], tags=["Instructores"],
         summary="Listar instructores", description="Lista los instructores ordenados por nombre.")
def listar_instructores(db: Session = Depends(get_db)):
    return db.scalars(select(Instructor).order_by(Instructor.nombre)).all()


# ---------- Cursos ----------

@app.post("/cursos", status_code=status.HTTP_201_CREATED, response_model=CursoOut, tags=["Cursos"],
          summary="Registrar un curso", description="Registra un curso con su temario.",
          responses={404: {"description": "Instructor no encontrado."}})
def crear_curso(datos: CursoCreate, db: Session = Depends(get_db)):
    if not db.get(Instructor, datos.instructor_id):
        raise HTTPException(status_code=404, detail="Instructor no encontrado")
    curso = Curso(
        titulo=datos.titulo,
        descripcion=datos.descripcion,
        precio_centavos=int(datos.precio * 100),
        cupo_maximo=datos.cupo_maximo,
        instructor_id=datos.instructor_id,
        temas=[Tema(titulo=t.titulo, horas=t.horas) for t in datos.temas],
    )
    db.add(curso)
    db.commit()
    db.refresh(curso)
    return curso


@app.get("/cursos", response_model=list[CursoOut], tags=["Cursos"], summary="Listar el catálogo",
         description="Retorna los cursos activos ordenados por título.")
def listar_cursos(db: Session = Depends(get_db)):
    return db.scalars(select(Curso).where(Curso.activo.is_(True)).order_by(Curso.titulo)).all()


@app.get("/cursos/{curso_id}", response_model=CursoOut, tags=["Cursos"], summary="Consultar un curso",
         description="Detalle del curso: precio, temario, lugares disponibles y estado.",
         responses={404: {"description": "Curso no encontrado."}})
def obtener_curso(curso_id: int, db: Session = Depends(get_db)):
    return buscar_curso(db, curso_id)


@app.patch("/cursos/{curso_id}", response_model=CursoOut, tags=["Cursos"], summary="Editar un curso",
           description="Actualización parcial: solo cambia los campos enviados.",
           responses={404: {"description": "Curso no encontrado."},
                      409: {"description": "El cupo es menor a los lugares ocupados."}})
def editar_curso(curso_id: int, datos: CursoUpdate, db: Session = Depends(get_db)):
    curso = buscar_curso(db, curso_id)
    cambios = datos.model_dump(exclude_unset=True, exclude_none=True)
    if "precio" in cambios:
        cambios["precio_centavos"] = int(cambios.pop("precio") * 100)
    if cambios:
        consulta = update(Curso).where(Curso.id == curso_id)
        if "cupo_maximo" in cambios:
            consulta = consulta.where(Curso.lugares_ocupados <= cambios["cupo_maximo"])
        resultado = db.execute(consulta.values(**cambios).execution_options(synchronize_session=False))
        if resultado.rowcount == 0:
            db.rollback()
            raise HTTPException(status_code=409, detail="El cupo no puede ser menor a los lugares ocupados")
        db.commit()
        db.refresh(curso)
    return curso


@app.delete("/cursos/{curso_id}", status_code=status.HTTP_204_NO_CONTENT, tags=["Cursos"],
            summary="Inactivar un curso",
            description="Borrado lógico. No se permite si el curso tiene lugares ocupados.",
            responses={404: {"description": "Curso no encontrado."},
                       409: {"description": "El curso tiene lugares ocupados."}})
def inactivar_curso(curso_id: int, db: Session = Depends(get_db)):
    buscar_curso(db, curso_id)
    resultado = db.execute(
        update(Curso)
        .where(Curso.id == curso_id, Curso.lugares_ocupados == 0)
        .values(activo=False)
        .execution_options(synchronize_session=False)
    )
    if resultado.rowcount == 0:
        db.rollback()
        raise HTTPException(status_code=409, detail="No se puede inactivar un curso con lugares ocupados")
    db.commit()


# ---------- Reservas ----------

@app.post("/cursos/{curso_id}/reservas", status_code=status.HTTP_201_CREATED, response_model=ReservaOut,
          tags=["Reservas"], summary="Bloquear un lugar",
          description="Aparta un lugar antes de cobrar. Si se repite la misma referencia vigente, devuelve la reserva existente sin ocupar otro lugar.",
          responses={404: {"description": "Curso no encontrado."},
                     409: {"description": "Curso agotado o inactivo, alumno ya inscrito, o referencia no válida."}})
def bloquear_lugar(curso_id: int, datos: ReservaCreate, db: Session = Depends(get_db)):
    existente = buscar_reserva(db, datos.referencia)
    if existente:
        return validar_repetida(existente, curso_id, datos.estudiante_id)

    buscar_curso(db, curso_id)

    # Comprobar y ocupar en UNA sola instrucción: dos peticiones no pueden ganar el último lugar
    resultado = db.execute(
        update(Curso)
        .where(Curso.id == curso_id, Curso.activo.is_(True),
               Curso.lugares_ocupados < Curso.cupo_maximo)
        .values(lugares_ocupados=Curso.lugares_ocupados + 1)
        .execution_options(synchronize_session=False)
    )
    if resultado.rowcount == 0:
        db.rollback()
        # Pudo ganar otro reintento con la misma referencia mientras esperábamos
        existente = buscar_reserva(db, datos.referencia)
        if existente:
            return validar_repetida(existente, curso_id, datos.estudiante_id)
        raise HTTPException(status_code=409, detail="El curso está agotado o inactivo")

    reserva = Reserva(referencia=datos.referencia, curso_id=curso_id, estudiante_id=datos.estudiante_id)
    db.add(reserva)
    try:
        db.commit()  # el lugar y la reserva se guardan juntos o no se guarda nada
    except IntegrityError:
        db.rollback()
        existente = buscar_reserva(db, datos.referencia)
        if existente:
            return validar_repetida(existente, curso_id, datos.estudiante_id)
        raise HTTPException(status_code=409, detail="El estudiante ya tiene un lugar en este curso")
    return reserva


@app.get("/reservas/{referencia}", response_model=ReservaOut, tags=["Reservas"],
         summary="Consultar una reserva", description="Muestra el estado actual de una reserva.",
         responses={404: {"description": "Reserva no encontrada."}})
def obtener_reserva(referencia: str, db: Session = Depends(get_db)):
    return exigir_reserva(db, referencia)


@app.patch("/reservas/{referencia}/confirmar", response_model=ReservaOut, tags=["Reservas"],
           summary="Confirmar una reserva",
           description="Se usa cuando el pago fue aprobado. Se puede repetir sin efectos extra.",
           responses={404: {"description": "Reserva no encontrada."},
                      409: {"description": "La reserva ya fue liberada."}})
def confirmar_reserva(referencia: str, db: Session = Depends(get_db)):
    db.execute(
        update(Reserva)
        .where(Reserva.referencia == referencia, Reserva.estado == "BLOQUEADA")
        .values(estado="CONFIRMADA")
        .execution_options(synchronize_session=False)
    )
    db.commit()
    reserva = exigir_reserva(db, referencia)
    if reserva.estado == "LIBERADA":
        raise HTTPException(status_code=409, detail="No se puede confirmar una reserva liberada")
    return reserva


@app.patch("/reservas/{referencia}/liberar", response_model=ReservaOut, tags=["Reservas"],
           summary="Liberar un lugar (rollback)",
           description="Transacción compensatoria: devuelve el lugar si el cobro falla. Repetirla no descuenta dos veces.",
           responses={404: {"description": "Reserva no encontrada."},
                      409: {"description": "La reserva ya está confirmada."}})
def liberar_reserva(referencia: str, db: Session = Depends(get_db)):
    resultado = db.execute(
        update(Reserva)
        .where(Reserva.referencia == referencia, Reserva.estado == "BLOQUEADA")
        .values(estado="LIBERADA")
        .execution_options(synchronize_session=False)
    )
    if resultado.rowcount == 1:
        curso_id = db.scalar(select(Reserva.curso_id).where(Reserva.referencia == referencia))
        db.execute(
            update(Curso)
            .where(Curso.id == curso_id)
            .values(lugares_ocupados=Curso.lugares_ocupados - 1)
            .execution_options(synchronize_session=False)
        )
    db.commit()
    reserva = exigir_reserva(db, referencia)
    if reserva.estado == "CONFIRMADA":
        raise HTTPException(status_code=409, detail="No se puede liberar una reserva confirmada")
    return reserva
