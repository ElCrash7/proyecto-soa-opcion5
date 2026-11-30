# Plataforma de Cursos en Línea y Certificados (Opción 5: Plataforma de Cursos en Línea y Certificados, estilo Udemy)

Proyecto final de Arquitectura Orientada a Servicios: 6 microservicios con FastAPI, una base de datos SQLite por servicio, comunicación HTTP síncrona y mensajería asíncrona con RabbitMQ.

## Contenido

1. [Datos del alumno](#1-datos-del-alumno)
2. [Descripción y arquitectura](#2-descripción-y-arquitectura)
3. [Catálogo de microservicios](#3-catálogo-de-microservicios)
4. [Requisitos e instalación](#4-requisitos-e-instalación)
5. [Ejecución](#5-ejecución)
6. [Guía de pruebas](#6-guía-de-pruebas)
7. [Evidencias](#7-evidencias)
8. [Alcance y limitaciones](#8-alcance-y-limitaciones)

---

## 1. Datos del alumno

**Cristian Ledesma Ortiz** - Matrícula **22140773**

---

## 2. Descripción y arquitectura

### Lógica de negocio

La plataforma permite que un estudiante se inscriba en un curso, realice un pago (simulado), complete el curso y reciba un certificado en PDF con una insignia digital.

1. **Inscripción.** El orquestador (:8003) valida el curso (:8001) y al estudiante (:8002), bloquea un lugar, cobra el precio del curso (:8004) y confirma el lugar.
2. **Rollback distribuido.** Si un paso falla, el orquestador ejecuta las acciones compensatorias necesarias: libera el lugar y, si pudo haberse cobrado, solicita el reembolso. Si no logra completarlas, la inscripción queda en `REVERSION_PENDIENTE` y se puede reintentar con `POST /inscripciones/{referencia}/revertir`.
3. **Finalización.** Al completar el curso, se registra un avance de 100 en :8002 y se genera el evento `curso.completado`. La respuesta no espera al certificado.
4. **Certificado.** Los workers de :8005 generan el PDF, le agregan un sello HMAC-SHA256 y publican `certificado.generado`.
5. **Notificaciones.** :8006 registra y envía (o simula) los correos de inscripción, curso completado y certificado listo.

### Diagrama de arquitectura

Flechas continuas: llamadas HTTP síncronas. Flechas punteadas: mensajería asíncrona. Las líneas sin flecha unen cada servicio con su base de datos. Colores: azul, microservicios; verde, bases SQLite; naranja, RabbitMQ; rojo, manejo de fallos.

```mermaid
flowchart TB
    CLIENTE["Cliente<br/>Frontend :5500 / Swagger / Thunder Client"]
        S3["<b>:8003 Inscripciones</b><br/>Orquestador"]
        DB3[("inscripciones.db")]
        S1["<b>:8001 Cursos y Contenidos</b>"]
        DB1[("cursos.db")]
        S2["<b>:8002 Estudiantes</b>"]
        DB2[("estudiantes.db")]
        S4["<b>:8004 Pagos</b>"]
        DB4[("pagos.db")]
        EX{{"plataforma.eventos<br/>exchange topic"}}
        QC[["certificados_queue"]]
        QN[["notificaciones_queue"]]
        DLX{{"plataforma.dlx<br/>exchange direct"}}
        DLQC[["certificados_dlq"]]
        DLQN[["notificaciones_dlq"]]

    S5["<b>:8005 Certificados</b><br/>2 workers en competencia"]
    DB5[("certificados.db")]
    S6["<b>:8006 Notificaciones</b>"]
    DB6[("notificaciones.db")]
    CORREO["Resend (modo real)<br/>o correo simulado"]

    CLIENTE -->|"POST /inscripciones<br/>POST /inscripciones/{ref}/completar"| S3
    S3 -->|"GET /cursos/{id}<br/>POST /cursos/{id}/reservas<br/>PATCH /reservas/{ref}/confirmar<br/>PATCH /reservas/{ref}/liberar"| S1
    S3 -->|"GET /estudiantes/{id}<br/>PATCH /estudiantes/{id}/avance/{curso_id}"| S2
    S3 -->|"POST /pagos<br/>PATCH /pagos/{ref}/reembolsar"| S4

    S3 --- DB3
    S1 --- DB1
    S2 --- DB2
    S4 --- DB4
    S5 --- DB5
    S6 --- DB6

    S3 -. "inscripcion.confirmada<br/>curso.completado" .-> EX
    EX -. "curso.completado" .-> QC
    EX -. "inscripcion.confirmada<br/>curso.completado<br/>certificado.generado" .-> QN
    QC -. "consume" .-> S5
    S5 -. "certificado.generado" .-> EX
    QN -. "consume" .-> S6
    S6 --> CORREO

    QC -. "NACK tras 3 intentos" .-> DLX
    QN -. "NACK tras 3 intentos" .-> DLX
    DLX -. "routing key: certificados_dlq" .-> DLQC
    DLX -. "routing key: notificaciones_dlq" .-> DLQN

    classDef servicio fill:#dbeafe,stroke:#1d4ed8,color:#111
    classDef base fill:#dcfce7,stroke:#15803d,color:#111
    classDef mq fill:#ffedd5,stroke:#c2410c,color:#111
    classDef fallo fill:#fee2e2,stroke:#b91c1c,color:#111
    class S1,S2,S3,S4,S5,S6 servicio
    class DB1,DB2,DB3,DB4,DB5,DB6 base
    class EX,QC,QN mq
    class DLX,DLQC,DLQN fallo
```

El cliente y el frontend también consultan directamente algunas API (cursos, estudiantes y certificados). Esas consultas se omiten para que el diagrama sea legible.

### Patrones de comunicación

| Patrón | Cómo se aplica |
|---|---|
| **HTTP síncrono** | El orquestador llama a :8001, :8002 y :8004 con HTTPX, con un límite de espera de 5 segundos. |
| **Orquestación y compensación** | :8003 coordina la inscripción y deshace las operaciones cuando un paso falla. |
| **Work Queue / Competing Consumers** | Dos workers de :8005 consumen `certificados_queue` con `prefetch_count=1`. |
| **Publish/Subscribe** | `curso.completado` llega a `certificados_queue` y a `notificaciones_queue`. |
| **Routing** | El exchange `topic` entrega según la routing key. El exchange `direct` envía cada fallo a su DLQ. |
| **Dead Letter Queue** | Se hacen 3 intentos en total. Al fallar el último, se envía NACK sin reencolar y el mensaje pasa a la DLQ. |
| **Outbox transaccional** | :8003 guarda el cambio de estado y el evento en el mismo *commit*. Un hilo lo publica después y reintenta si RabbitMQ no está disponible. |
| **Idempotencia** | La `referencia` y el `evento_id` se usan para reconocer operaciones repetidas. |

### Colas y routing keys

| Cola | Exchange de entrada | Routing keys | DLQ (mediante `plataforma.dlx`) |
|---|---|---|---|
| `certificados_queue` | `plataforma.eventos` | `curso.completado` | `certificados_dlq` |
| `notificaciones_queue` | `plataforma.eventos` | `inscripcion.confirmada`, `curso.completado`, `certificado.generado` | `notificaciones_dlq` |

Los exchanges, las colas y los mensajes se declaran como duraderos o persistentes. Para reintentar, el consumidor publica una copia del mensaje en su misma cola con el encabezado `x-intentos` y después confirma el original.

### Estructura del repositorio

```text
├── .vscode/launch.json        # Ejecución simultánea
├── servicio_1_catalogo/       # :8001 Cursos y Contenidos
├── servicio_2_usuarios/       # :8002 Estudiantes
├── servicio_3_orquestador/    # :8003 Inscripciones
├── servicio_4_pagos/          # :8004 Pagos
├── servicio_5_worker_a/       # :8005 Emisión de Certificados
├── servicio_6_worker_b/       # :8006 Notificaciones y Diplomas
├── frontend/                  # Interfaz web (HTML, CSS y JavaScript)
├── pruebas/                   # Colección de peticiones y scripts de prueba
├── docs/                      # Evidencias
├── .env.example
├── requirements.txt
└── README.md
```

---

## 3. Catálogo de microservicios

Cada servicio accede solamente a su propia base de datos. Los eventos incluyen los datos que necesitan los consumidores.

| Puerto | Microservicio | Base SQLite | Endpoints principales | Rol en RabbitMQ |
|---|---|---|---|---|
| 8001 | Cursos y Contenidos | `cursos.db` | `GET`, `POST /instructores`<br>`GET`, `POST /cursos`<br>`GET`, `PATCH`, `DELETE /cursos/{id}`<br>`POST /cursos/{id}/reservas`<br>`GET /reservas/{ref}`<br>`PATCH /reservas/{ref}/confirmar`<br>`PATCH /reservas/{ref}/liberar` | N/A |
| 8002 | Estudiantes | `estudiantes.db` | `GET`, `POST /estudiantes`<br>`GET`, `PATCH`, `DELETE /estudiantes/{id}`<br>`GET /estudiantes/{id}/avance`<br>`PATCH /estudiantes/{id}/avance/{curso_id}` | N/A |
| 8003 | Inscripciones (orquestador) | `inscripciones.db` | `GET`, `POST /inscripciones`<br>`GET /inscripciones/{ref}`<br>`POST /inscripciones/{ref}/revertir`<br>`POST /inscripciones/{ref}/completar`<br>`GET /eventos` | **Productor** |
| 8004 | Pagos | `pagos.db` | `GET`, `POST /pagos`<br>`GET /pagos/{ref}`<br>`PATCH /pagos/{ref}/reembolsar` | N/A |
| 8005 | Emisión de Certificados | `certificados.db` | `GET /certificados`<br>`GET /certificados/verificar/{codigo}`<br>`GET /certificados/{codigo}/pdf`<br>`GET /workers`, `GET /logs`<br>`POST /pruebas/mensaje-fallido` | **Consumidor y Productor** |
| 8006 | Notificaciones y Diplomas | `notificaciones.db` | `GET /notificaciones`<br>`GET /estado`, `GET /logs`<br>`POST /pruebas/mensaje-fallido` | **Consumidor** |

Todos tienen `GET /health` y documentación interactiva en `http://localhost:<puerto>/docs`. El endpoint de pruebas de :8005 y :8006 publica un mensaje defectuoso en su propia cola.

---

## 4. Requisitos e instalación

### Requisitos

- **Python 3.10 o superior** (el proyecto se probó con Python 3.13 en Windows).
- **RabbitMQ** con el panel de administración.
- **Git**.
- Opcional: VS Code con las extensiones **Python** y **Thunder Client**.

### Instalación (Windows PowerShell)

```powershell
git clone https://github.com/ElCrash7/proyecto-soa-opcion5.git
cd proyecto-soa-opcion5
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env   # solo si todavía no existe un .env
```

En Linux o macOS, activar el entorno con `source .venv/bin/activate` y copiar el archivo con `cp .env.example .env`.

### Iniciar RabbitMQ

Con Docker:

```bash
docker run -d --name rabbitmq -p 5672:5672 -p 15672:15672 rabbitmq:3-management
```

Como alternativa, se puede usar RabbitMQ instalado como servicio de Windows, con el plugin de administración activo (así se desarrolló este proyecto). No es necesario usar ambas opciones.

Panel: http://localhost:15672 (usuario `guest`, contraseña `guest`, solo para uso local).

### Variables de entorno

El archivo `.env` va en la raíz del proyecto y **no se sube al repositorio**.

| Variable | Descripción |
|---|---|
| `RABBITMQ_URL` | Conexión a RabbitMQ. Local: `amqp://guest:guest@localhost:5672/` |
| `FIRMA_SECRETA` | Clave privada para el sello de los certificados. Usa un valor largo y aleatorio. Si se cambia, los certificados anteriores dejan de verificarse como válidos. |
| `EMAIL_MODO` | `simulado` (predeterminado) o `real`. Se lee al iniciar :8006. |
| `RESEND_API_KEY` | Clave de Resend. Solo se necesita en modo `real`. |
| `RESEND_FROM` | Remitente de un dominio verificado en Resend. Solo para modo `real`. |

Los correos de `example.com`, `example.org` y `example.net` siempre se simulan.

Opcionalmente, las direcciones y el rendimiento se pueden cambiar con `CURSOS_URL`, `ESTUDIANTES_URL`, `PAGOS_URL`, `CERTIFICADOS_URL_PUBLICA`, `FRONTEND_ORIGINS`, `NUM_WORKERS` (2) y `SEGUNDOS_RENDER` (4, simula la tarea pesada). Para ejecutar en local no hace falta definirlas.

---

## 5. Ejecución

Antes de iniciar, se comprueba que RabbitMQ esté encendido.

### Opción A: VS Code (todo junto)

1. Abrir la carpeta raíz del proyecto en VS Code.
2. Seleccionar el intérprete de `.venv` (`Python: Select Interpreter`).
3. Abrir **Run and Debug**.
4. Elegir **Todos los servicios** y presionar **F5**.

La configuración de [`.vscode/launch.json`](.vscode/launch.json) inicia los 6 servicios y el frontend. Cada uno se puede detener por separado.

### Opción B: terminales

Usar una terminal por servicio, cada una iniciada en la raíz del proyecto y con el entorno virtual activado.

```powershell
# Terminal 1
cd servicio_1_catalogo
uvicorn main:app --port 8001 --reload
```
```powershell
# Terminal 2
cd servicio_2_usuarios
uvicorn main:app --port 8002 --reload
```
```powershell
# Terminal 3
cd servicio_3_orquestador
uvicorn main:app --port 8003 --reload
```
```powershell
# Terminal 4
cd servicio_4_pagos
uvicorn main:app --port 8004 --reload
```
```powershell
# Terminal 5
cd servicio_5_worker_a
uvicorn main:app --port 8005 --reload
```
```powershell
# Terminal 6
cd servicio_6_worker_b
uvicorn main:app --port 8006 --reload
```

Frontend (opcional), desde la raíz:

```powershell
python -m http.server 5500 --bind 127.0.0.1 --directory frontend
```

Abrir http://localhost:5500. La interfaz permite registrarse o entrar con un ID, ver cursos, inscribirse con pago simulado, completar un curso y abrir el certificado. No tiene inicio de sesión.

### Datos iniciales

Las bases de datos se crean al iniciar los servicios. No se requiere ningún script adicional. Los datos semilla se insertan cuando la base está vacía:

| Tipo | Datos |
|---|---|
| Instructores | Ana Torres, Luis Méndez |
| Curso 1 | Python desde cero, $299, cupo 30 |
| Curso 2 | Microservicios con FastAPI, $499, cupo 25 |
| Curso 3 | Taller intensivo de SOA, $199, **cupo 1** |
| Estudiantes | 1: Carlos Ramírez, 2: María López, 3: Pedro Inactivo (inactivo) |

---

## 6. Guía de pruebas

### Cómo usar la colección

La colección [`pruebas/coleccion_prueba.json`](pruebas/coleccion_prueba.json) se importa en Thunder Client (**Collections → Import**). Se requiere envíar las peticiones una por una y en orden, sin ejecutar toda la colección de golpe, porque hay pasos manuales. Donde la URL diga `PEGA_...`, reemplazar ese texto por la `referencia` o el `evento_id` de la respuesta anterior.

La colección usa cursos y estudiantes específicos. Para repetirla desde cero, se necesita detener los servicios y borrar las bases locales. **Esto elimina todos sus datos**, pero no los mensajes de RabbitMQ:

```powershell
Get-ChildItem .\servicio_* -Recurse -Filter *.db | Remove-Item
```

Para las pruebas se recomienda `EMAIL_MODO=simulado`.

### Escenario 1: flujo feliz

`POST http://localhost:8003/inscripciones`

```json
{
  "estudiante_id": 1,
  "curso_id": 2,
  "metodo_pago": "SIMULAR_APROBADO"
}
```

**Resultado esperado:** `201 Created` con estado `CONFIRMADA`.

Comprobaciones:
- `GET http://localhost:8003/eventos`: `inscripcion.confirmada` aparece con `publicado: true` (puede tardar unos segundos).
- `GET http://localhost:8001/reservas/{referencia}`: `CONFIRMADA`.
- `GET http://localhost:8004/pagos/{referencia}`: `APROBADO`.

### Escenario 2: transacción compensatoria por pago rechazado

Primero, `GET http://localhost:8001/cursos/3` debe mostrar `DISPONIBLE` y `lugares_ocupados: 0`.

`POST http://localhost:8003/inscripciones`

```json
{
  "estudiante_id": 2,
  "curso_id": 3,
  "metodo_pago": "SIMULAR_RECHAZO"
}
```

**Resultado esperado:** `402 Payment Required`; `detail` incluye la referencia y el estado `RECHAZADA`.

Comprobaciones del rollback:
- `GET http://localhost:8001/reservas/{referencia}`: `LIBERADA`.
- `GET http://localhost:8001/cursos/3`: de nuevo `DISPONIBLE` y `lugares_ocupados: 0`.

Como el curso 3 tiene un solo lugar, esto demuestra que no queda bloqueado.

### Escenario 3: desacoplamiento asíncrono

1. Detener **solamente** :8005.
2. Envíar `POST http://localhost:8003/inscripciones`:

   ```json
   {
     "estudiante_id": 2,
     "curso_id": 1,
     "metodo_pago": "SIMULAR_APROBADO"
   }
   ```

   **Resultado esperado:** `201 Created`.
3. Envíar `POST http://localhost:8003/inscripciones/{referencia}/completar` (sin cuerpo).
   **Resultado esperado:** `202 Accepted` de inmediato.
4. En RabbitMQ, `certificados_queue` muestra 1 mensaje pendiente y 0 consumidores (partiendo de una cola vacía).
5. Encender :8005. Los workers procesan el mensaje pendiente.
6. Comprobar:
   - `GET http://localhost:8005/certificados?referencia={referencia}`: devuelve el certificado.
   - `GET http://localhost:8006/notificaciones?referencia={referencia}`: devuelve 3 notificaciones.

La respuesta de `/completar` puede mostrar `publicado: false`, porque la publicación ocurre en segundo plano. Al consultar después `GET /eventos`, cambia a `true` cuando RabbitMQ confirma la recepción.

### Escenario 4: manejo de fallos y DLQ

**A. Excepción durante el procesamiento** - `POST http://localhost:8005/pruebas/mensaje-fallido`

```json
{
  "tipo": "EXCEPCION_SIMULADA"
}
```

**B. Mensaje con datos inválidos** - `POST http://localhost:8006/pruebas/mensaje-fallido`

```json
{
  "tipo": "PAYLOAD_INVALIDO"
}
```

**Resultado esperado:** `202 Accepted` con un `evento_id`. Después de unos 10 segundos:
- `GET /logs?evento_id={evento_id}`, en el puerto correspondiente: 2 registros `REINTENTO` y 1 `ENVIADO_DLQ`.
- En el panel de RabbitMQ, la DLQ correspondiente tiene un mensaje más.
- El servicio continúa funcionando. En :8006 se puede comprobar con `GET /estado` (`consumidor_conectado: true`).

### Ejemplo con cURL

En Linux, macOS o Git Bash:

```bash
curl -i -X POST http://localhost:8003/inscripciones \
  -H "Content-Type: application/json" \
  -d '{"estudiante_id": 1, "curso_id": 1, "metodo_pago": "SIMULAR_APROBADO"}'
```

### Scripts de prueba automatizados

La carpeta `pruebas/` incluye los scripts usados durante el desarrollo por etapas. Se ejecutan desde la raíz con `python pruebas/<archivo>.py`. Algunos crean datos de prueba en las bases locales.

| Script | Requiere |
|---|---|
| `probar_cursos.py` | :8001 |
| `probar_estudiantes.py` | :8002 |
| `probar_pagos.py` | :8004 |
| `probar_orquestador.py` | :8001 a :8004 |
| `probar_eventos.py` | RabbitMQ y :8001 a :8004, **con :8005 y :8006 detenidos** |
| `probar_certificados.py` | RabbitMQ y :8001 a :8005 |
| `probar_notificaciones.py` | RabbitMQ y los 6 servicios |

---

## 7. Evidencias

Capturas tomadas durante la ejecución local. Las pruebas de la colección se hicieron con el correo en modo simulado. Las capturas de correos recibidos corresponden a una prueba aparte en modo real.

En las capturas del panel aparecen además colas y un exchange de prácticas anteriores (`Cola caja`, `cola_eip_regulares`, `cola_eip_urgentes` y `eventos_eip_topic`) que **no forman parte de este proyecto**. Los exchanges que comienzan con `amq.` son propios de RabbitMQ.

### 7.1 Evidencias principales

#### Swagger del orquestador
![Swagger del orquestador](docs/01-swagger-orquestador.png)

#### RabbitMQ: exchanges
![Exchanges de RabbitMQ](docs/02-exchanges.png)

#### RabbitMQ: colas con mensajes en las DLQ
![Colas con mensajes en las DLQ](docs/03-colas-con-dlq.png)

#### Rollback: pago rechazado
![Pago rechazado con respuesta 402](docs/10-rollback-pago-402.png)

#### Rollback: curso nuevamente disponible
![Curso disponible después del rollback](docs/12-rollback-curso-disponible.png)

### 7.2 Flujo feliz

#### Inscripción confirmada (201)
![Inscripción confirmada](docs/05-feliz-inscripcion-201.png)

#### Evento publicado
![Evento publicado](docs/06-feliz-evento-publicado.png)

#### Reserva confirmada
![Reserva confirmada](docs/07-feliz-reserva-confirmada.png)

#### Pago aprobado
![Pago aprobado](docs/08-feliz-pago-aprobado.png)

### 7.3 Detalle del rollback

#### Curso antes del rechazo
![Curso antes del rechazo](docs/09-rollback-curso-antes.png)

#### Reserva liberada
![Reserva liberada](docs/11-rollback-reserva-liberada.png)

### 7.4 Desacoplamiento asíncrono

#### Inscripción con :8005 detenido
![Inscripción sin el servicio de certificados](docs/13-async-inscripcion-sin-worker.png)

#### Curso completado (202)
![Curso completado con respuesta 202](docs/14-async-completar-202.png)

#### Mensaje en espera
![Mensaje en espera en certificados_queue](docs/15-async-mensaje-en-cola.png)

#### Cola sin consumidores
![Cola sin consumidores](docs/16-async-cola-sin-consumidores.png)

#### Cola procesada al encender :8005
![Cola procesada con dos consumidores](docs/17-async-cola-procesada.png)

#### Certificado generado
![Certificado generado](docs/18-async-certificado-generado.png)

#### Notificaciones registradas
![Notificaciones registradas](docs/19-async-notificaciones.png)

### 7.5 Reintentos y DLQ

#### Fallo provocado en certificados
![Fallo provocado en certificados](docs/20-dlq-fallo-certificados.png)

#### Reintentos en certificados
![Reintentos en certificados](docs/21-dlq-reintentos-certificados.png)

#### Detalle de certificados_dlq
![Detalle de certificados_dlq](docs/22-dlq-detalle-certificados.png)

#### Fallo provocado en notificaciones
![Fallo provocado en notificaciones](docs/23-dlq-fallo-notificaciones.png)

#### Reintentos en notificaciones
![Reintentos en notificaciones](docs/24-dlq-reintentos-notificaciones.png)

#### El consumidor sigue conectado
![Consumidor de notificaciones conectado](docs/25-dlq-consumidor-activo.png)

### 7.6 Ejecución simultánea, correos y certificado

#### Servicios activos y envío en modo real
![Servicios activos en VS Code](docs/04-servicios-activos-correo-real.png)

#### Correo: inscripción confirmada
![Correo de inscripción confirmada](docs/26-correo-inscripcion.png)

#### Correo: curso completado
![Correo de curso completado](docs/27-correo-curso-completado.png)

#### Correo: certificado listo
![Correo de certificado listo](docs/28-correo-certificado-listo.png)

#### Certificado en PDF
![Certificado en PDF](docs/29-certificado-pdf.png)

---

## 8. Alcance y limitaciones

Es un proyecto académico de demostración:

- **Pagos simulados:** no se solicitan ni almacenan datos de tarjetas.
- **Sin autenticación:** las API no tienen control de usuarios. Antes de un uso real habría que proteger, como mínimo, reembolsos, datos personales y endpoints de prueba.
- **Reembolso manual:** llamar directamente al endpoint de reembolso de :8004 no cancela la inscripción, la reserva ni el certificado.
- **Sello del certificado:** HMAC-SHA256 permite que :8005 verifique que los datos registrados coinciden con el sello. No es una firma electrónica con validez legal.
- **Enlaces locales:** con la configuración predeterminada, el enlace del certificado usa `localhost` y solo funciona en el equipo que ejecuta :8005.
