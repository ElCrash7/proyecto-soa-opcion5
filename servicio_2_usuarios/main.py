"""Servicio de Estudiantes (:8002)."""
import os
from contextlib import asynccontextmanager
from datetime import datetime, timezone

from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import func, or_, select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from database import Base, SessionLocal, engine, get_db
from models import Avance, Estudiante
from schemas import (
    AvanceOut,
    AvanceUpdate,
    EstudianteCreate,
    EstudianteOut,
    EstudianteUpdate,
    SaludOut,
)


def cargar_datos_semilla() -> None:
    """Inserta estudiantes ficticios solo si la base está vacía."""
    with SessionLocal() as db:
        if db.scalar(select(Estudiante.id).limit(1)):
            return
        db.add(Estudiante(nombre="Carlos Ramírez", email="carlos.ramirez@example.com"))
        db.add(Estudiante(nombre="María López", email="maria.lopez@example.com"))
        # Inactivo a propósito: sirve para probar la validación del orquestador
        db.add(Estudiante(nombre="Pedro Inactivo", email="pedro.inactivo@example.com", activo=False))
        db.commit()


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
    cargar_datos_semilla()
    yield


app = FastAPI(
    title="Servicio de Estudiantes",
    version="1.0.0",
    description="Perfiles de alumnos y avance en la plataforma. Base de datos propia: estudiantes.db.",
    openapi_tags=[
        {"name": "Estudiantes", "description": "Perfiles de los alumnos."},
        {"name": "Avance", "description": "Progreso de cada alumno en sus cursos."},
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


def buscar_estudiante(db: Session, estudiante_id: int) -> Estudiante:
    estudiante = db.get(Estudiante, estudiante_id)
    if not estudiante:
        raise HTTPException(status_code=404, detail="Estudiante no encontrado")
    return estudiante


def guardar_estudiante(db: Session) -> None:
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="El email ya está registrado")


@app.get("/health", response_model=SaludOut, tags=["Salud"], summary="Verificar el servicio",
         description="Permite comprobar que el servicio está encendido.")
def salud():
    return {"servicio": "estudiantes", "estado": "ok"}


# ---------- Estudiantes ----------

@app.post("/estudiantes", status_code=status.HTTP_201_CREATED, response_model=EstudianteOut,
          tags=["Estudiantes"], summary="Registrar un estudiante",
          description="Registra un estudiante activo. El email debe ser único.",
          responses={409: {"description": "El email ya está registrado."}})
def crear_estudiante(datos: EstudianteCreate, db: Session = Depends(get_db)):
    estudiante = Estudiante(nombre=datos.nombre, email=datos.email.lower())
    db.add(estudiante)
    guardar_estudiante(db)
    return estudiante


@app.get("/estudiantes", response_model=list[EstudianteOut], tags=["Estudiantes"],
         summary="Listar estudiantes", description="Lista todos los estudiantes ordenados por nombre.")
def listar_estudiantes(db: Session = Depends(get_db)):
    return db.scalars(select(Estudiante).order_by(Estudiante.nombre)).all()


@app.get("/estudiantes/{estudiante_id}", response_model=EstudianteOut, tags=["Estudiantes"],
         summary="Consultar un estudiante",
         description="Detalle del estudiante. El orquestador lo usa para validar que exista y esté activo.",
         responses={404: {"description": "Estudiante no encontrado."}})
def obtener_estudiante(estudiante_id: int, db: Session = Depends(get_db)):
    return buscar_estudiante(db, estudiante_id)


@app.patch("/estudiantes/{estudiante_id}", response_model=EstudianteOut, tags=["Estudiantes"],
           summary="Editar nombre o email",
           description="Actualización parcial: solo cambia los campos enviados.",
           responses={404: {"description": "Estudiante no encontrado."},
                      409: {"description": "El email ya está registrado."}})
def editar_estudiante(estudiante_id: int, datos: EstudianteUpdate, db: Session = Depends(get_db)):
    estudiante = buscar_estudiante(db, estudiante_id)
    if datos.nombre is not None:
        estudiante.nombre = datos.nombre
    if datos.email is not None:
        estudiante.email = datos.email.lower()
    guardar_estudiante(db)
    return estudiante


@app.delete("/estudiantes/{estudiante_id}", status_code=status.HTTP_204_NO_CONTENT,
            tags=["Estudiantes"], summary="Inactivar un estudiante",
            description="Borrado lógico: el perfil no se elimina, pasa a activo = False.",
            responses={404: {"description": "Estudiante no encontrado."}})
def inactivar_estudiante(estudiante_id: int, db: Session = Depends(get_db)):
    buscar_estudiante(db, estudiante_id).activo = False
    db.commit()


# ---------- Avance ----------

@app.patch("/estudiantes/{estudiante_id}/avance/{curso_id}", response_model=AvanceOut, tags=["Avance"],
           summary="Registrar el avance en un curso",
           description="Crea o actualiza el porcentaje. Un curso completado (100) no puede retroceder. "
                       "La inscripción y la existencia del curso las controla el orquestador.",
           responses={404: {"description": "Estudiante no encontrado."},
                      409: {"description": "Estudiante inactivo o curso ya completado."}})
def registrar_avance(estudiante_id: int, curso_id: int, datos: AvanceUpdate, db: Session = Depends(get_db)):
    if not buscar_estudiante(db, estudiante_id).activo:
        raise HTTPException(status_code=409, detail="El estudiante está inactivo")

    fecha = datetime.now(timezone.utc) if datos.porcentaje == 100 else None
    consulta = insert(Avance).values(
        estudiante_id=estudiante_id, curso_id=curso_id,
        porcentaje=datos.porcentaje, fecha_completado=fecha,
    )
    # Crea el avance o lo actualiza en una sola instrucción
    consulta = consulta.on_conflict_do_update(
        index_elements=[Avance.estudiante_id, Avance.curso_id],
        set_={
            "porcentaje": consulta.excluded.porcentaje,
            # Si ya estaba completado, conserva la primera fecha
            "fecha_completado": func.coalesce(Avance.fecha_completado, consulta.excluded.fecha_completado),
        },
        where=or_(Avance.porcentaje < 100, consulta.excluded.porcentaje == 100),
    )
    if db.execute(consulta).rowcount == 0:
        db.rollback()
        raise HTTPException(status_code=409, detail="El curso ya está completado; el avance no puede retroceder")
    db.commit()
    return db.get(Avance, (estudiante_id, curso_id))


@app.get("/estudiantes/{estudiante_id}/avance", response_model=list[AvanceOut], tags=["Avance"],
         summary="Consultar el avance",
         description="Lista el avance del estudiante en sus cursos.",
         responses={404: {"description": "Estudiante no encontrado."}})
def consultar_avance(estudiante_id: int, db: Session = Depends(get_db)):
    buscar_estudiante(db, estudiante_id)
    return db.scalars(
        select(Avance).where(Avance.estudiante_id == estudiante_id).order_by(Avance.curso_id)
    ).all()
