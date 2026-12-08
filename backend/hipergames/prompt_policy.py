"""Filtro ligero para no lanzar generación ante saludos o pruebas de conexión."""
import re

_GREETING_WORDS = {"hola", "holaa", "holi", "hi", "hello", "hey", "buenas", "buenos",
                   "dias", "tardes", "noches", "saludos", "tal", "adios", "chao"}
_TEST_WORDS = {"probar", "prueba", "pruebas", "pruebo", "probando", "test", "tests",
               "testing", "ping", "pong", "funciona", "funcionas", "funcionando",
               "conectar", "conecta", "conectado", "conectando", "conexion",
               "conexión", "verificar", "verifica", "verificando", "verificacion",
               "verificación", "demo", "ok", "okay", "vale", "listo", "echo"}
_FILLER_WORDS = {"de", "la", "el", "los", "las", "un", "una", "unos", "unas", "que",
                 "y", "a", "al", "en", "si", "sí", "no", "por", "para", "me", "te",
                 "se", "es", "estas", "estás", "como", "cómo", "puedes", "tu", "¿", "?"}


def is_trivial_prompt(prompt: str) -> bool:
    """True si el texto es solo un saludo o prueba, no una idea de juego."""
    words = re.findall(r"[\wáéíóúñ¿?]+", (prompt or "").lower())
    content = [word for word in words
               if word not in _GREETING_WORDS
               and word not in _TEST_WORDS
               and word not in _FILLER_WORDS]
    return not content
