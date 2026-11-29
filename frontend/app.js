// Los textos que vienen de las APIs se insertan como texto, nunca como HTML.
const $ = (id) => document.getElementById(id);
let estudiante = null;
let cursos = [];
let temporizador = null;
let esperas = 0;

function crear(etiqueta, texto, clase) {
  const el = document.createElement(etiqueta);
  if (texto !== undefined) el.textContent = texto;
  if (clase) el.className = clase;
  return el;
}

function avisar(texto, tipo = "info") {
  const aviso = $("aviso");
  aviso.textContent = texto;
  aviso.className = `aviso ${tipo}`;
  aviso.hidden = false;
}

// Convierte los errores de las APIs en un mensaje en español
function leerError(datos, codigo) {
  const detalle = datos && datos.detail;
  if (typeof detalle === "string") return detalle;
  if (Array.isArray(detalle)) {
    const campos = detalle.map((e) => e.loc[e.loc.length - 1]).join(", ");
    return `Revisa estos datos: ${campos}`;
  }
  if (detalle && detalle.mensaje) return `${detalle.mensaje}. Estado: ${detalle.estado}`;
  return `Error ${codigo}`;
}

async function pedir(url, metodo = "GET", cuerpo) {
  let respuesta;
  try {
    respuesta = await fetch(url, {
      method: metodo,
      headers: cuerpo ? { "Content-Type": "application/json" } : {},
      body: cuerpo ? JSON.stringify(cuerpo) : undefined,
    });
  } catch {
    throw new Error("No hay conexión con el servicio. Revisa que esté encendido.");
  }
  const datos = await respuesta.json().catch(() => null);
  if (!respuesta.ok) throw new Error(leerError(datos, respuesta.status));
  return datos;
}

// Desactiva el botón mientras se procesa, para evitar dobles clics
async function conBoton(boton, accion) {
  boton.disabled = true;
  try {
    await accion();
  } catch (error) {
    avisar(error.message, "error");
  } finally {
    boton.disabled = false;
  }
}

function recordar(id) {
  try {
    if (id) localStorage.setItem("estudiante_id", id);
    else localStorage.removeItem("estudiante_id");
  } catch { /* el navegador puede bloquear el almacenamiento */ }
}

function mostrarPerfil() {
  $("perfil-actual").textContent = estudiante
    ? `Hola, ${estudiante.nombre}. Tu ID es ${estudiante.id} (anótalo).`
    : "Regístrate o escribe tu ID de estudiante.";
  $("formularios").hidden = Boolean(estudiante);
  $("salir").hidden = !estudiante;
}

async function usarEstudiante(datos) {
  if (!datos.activo) throw new Error("Ese estudiante está inactivo");
  estudiante = datos;
  recordar(datos.id);
  mostrarPerfil();
  await cargarInscripciones();
}

async function cargarCursos() {
  try {
    cursos = await pedir(`${API.cursos}/cursos`);
  } catch (error) {
    $("cursos").textContent = error.message;
    return;
  }
  const tarjetas = cursos.map((curso) => {
    const tarjeta = crear("article");
    tarjeta.append(
      crear("h3", curso.titulo),
      crear("p", curso.descripcion),
      crear("p", `${curso.instructor.nombre} · ${curso.duracion_horas} horas`),
      crear("p", `$${curso.precio.toFixed(2)} MXN · Lugares: ${curso.lugares_disponibles}`),
      crear("span", curso.estado, `estado ${curso.estado}`),
    );
    const boton = crear("button", "Inscribirme");
    boton.disabled = curso.estado !== "DISPONIBLE";
    boton.onclick = () => conBoton(boton, () => inscribir(curso));
    tarjeta.append(boton);
    return tarjeta;
  });
  $("cursos").replaceChildren(...tarjetas);
}

async function inscribir(curso) {
  if (!estudiante) throw new Error("Primero regístrate o escribe tu ID");
  avisar("Procesando la inscripción...");
  try {
    await pedir(`${API.inscripciones}/inscripciones`, "POST", {
      estudiante_id: estudiante.id,
      curso_id: curso.id,
      metodo_pago: $("metodo").value,
    });
    avisar(`Inscripción confirmada: ${curso.titulo}`, "exito");
  } finally {
    // También tras un error, para ver el lugar liberado por el rollback
    await Promise.all([cargarCursos(), cargarInscripciones()]);
  }
}

async function cargarInscripciones() {
  clearTimeout(temporizador);
  if (!estudiante) {
    $("inscripciones").textContent = "Primero indica quién eres.";
    return;
  }
  const quien = estudiante.id;
  let mias, avances;
  try {
    const todas = await pedir(`${API.inscripciones}/inscripciones`);
    mias = todas.filter((i) => i.estudiante_id === quien);
    avances = await pedir(`${API.estudiantes}/estudiantes/${quien}/avance`);
  } catch (error) {
    $("inscripciones").textContent = error.message;
    return;
  }

  let pendientes = false;
  const filas = await Promise.all(mias.map(async (inscripcion) => {
    const curso = cursos.find((c) => c.id === inscripcion.curso_id);
    const fila = crear("article");
    fila.append(
      crear("h3", curso ? curso.titulo : `Curso ${inscripcion.curso_id}`),
      crear("span", inscripcion.estado, `estado ${inscripcion.estado}`),
      crear("p", `Referencia: ${inscripcion.referencia}`, "referencia"),
    );
    if (inscripcion.estado !== "CONFIRMADA") return fila;

    const completado = avances.some((a) => a.curso_id === inscripcion.curso_id && a.completado);
    let certificado = null;
    try {
      const lista = await pedir(
        `${API.certificados}/certificados?referencia=${encodeURIComponent(inscripcion.referencia)}`);
      certificado = lista[0] || null;
    } catch { /* :8005 apagado: el resto de la página sigue funcionando */ }

    if (certificado) {
      const enlace = crear("a", "Ver certificado (PDF)", "boton");
      enlace.href = `${API.certificados}/certificados/${encodeURIComponent(certificado.codigo)}/pdf`;
      enlace.target = "_blank";
      enlace.rel = "noopener";
      fila.append(enlace);
      return fila;
    }
    if (completado) {
      pendientes = true;
      fila.append(crear("p", "Curso completado. Certificado en preparación..."));
    }
    // Si ya hay avance pero no certificado, repetir es seguro: no duplica el evento
    const boton = crear("button", completado ? "Reintentar solicitud" : "Completar curso", completado ? "secundario" : "");
    boton.onclick = () => conBoton(boton, async () => {
      await pedir(`${API.inscripciones}/inscripciones/${inscripcion.referencia}/completar`, "POST");
      avisar("Curso completado. El certificado se genera en segundo plano.", "exito");
      esperas = 0;
      await cargarInscripciones();
    });
    fila.append(boton);
    return fila;
  }));

  if (!estudiante || estudiante.id !== quien) return; // cambió de estudiante mientras cargaba
  if (filas.length) $("inscripciones").replaceChildren(...filas);
  else $("inscripciones").textContent = "Todavía no tienes inscripciones.";

  // Consulta de nuevo cada 3 s (máximo 20 veces) mientras falte un certificado
  clearTimeout(temporizador);
  if (pendientes && esperas < 20) {
    esperas += 1;
    temporizador = setTimeout(cargarInscripciones, 3000);
  }
}

$("form-registro").onsubmit = (evento) => {
  evento.preventDefault();
  conBoton(evento.submitter, async () => {
    const datos = await pedir(`${API.estudiantes}/estudiantes`, "POST", {
      nombre: $("nombre").value,
      email: $("email").value,
    });
    await usarEstudiante(datos);
    avisar("Registro exitoso", "exito");
    evento.target.reset();
  });
};

$("form-id").onsubmit = (evento) => {
  evento.preventDefault();
  conBoton(evento.submitter, async () => {
    await usarEstudiante(await pedir(`${API.estudiantes}/estudiantes/${Number($("estudiante-id").value)}`));
    $("aviso").hidden = true;
    evento.target.reset();
  });
};

$("salir").onclick = () => {
  estudiante = null;
  recordar(null);
  clearTimeout(temporizador);
  $("aviso").hidden = true;
  mostrarPerfil();
  cargarInscripciones();
};

$("actualizar").onclick = (evento) => conBoton(evento.target, async () => {
  esperas = 0;
  await cargarCursos();
  await cargarInscripciones();
});

async function iniciar() {
  await cargarCursos();
  let guardado = null;
  try {
    guardado = localStorage.getItem("estudiante_id");
  } catch { /* sin almacenamiento */ }
  if (guardado) {
    try {
      await usarEstudiante(await pedir(`${API.estudiantes}/estudiantes/${Number(guardado)}`));
    } catch {
      recordar(null);
    }
  }
}

iniciar();
