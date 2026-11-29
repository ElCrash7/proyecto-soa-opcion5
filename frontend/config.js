// Direcciones de las APIs. En tu compu se usan los puertos locales.
const ES_LOCAL = ["localhost", "127.0.0.1"].includes(location.hostname);

const API = ES_LOCAL
  ? {
      cursos: "http://127.0.0.1:8001",
      estudiantes: "http://127.0.0.1:8002",
      inscripciones: "http://127.0.0.1:8003",
      certificados: "http://127.0.0.1:8005",
    }
  : {
      // Al desplegar, pega aquí las URL que te dé Render
      cursos: "",
      estudiantes: "",
      inscripciones: "",
      certificados: "",
    };
