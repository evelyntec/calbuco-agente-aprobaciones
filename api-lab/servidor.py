"""API de laboratorio del curso: datos ficticios de Calbuco.

Solo biblioteca estándar de Python. Ofrece cuatro formas de autenticación
(API Key, Basic Auth, JWT y OAuth 2.0), paginación por página y por cursor,
límite de tasa con Retry-After y fallas provocadas (401, 404, 429, 500, 503)
para practicar resiliencia sin cuentas externas.
"""
import base64
import hashlib
import hmac
import html
import json
import os
import re
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlencode, urlparse

API_KEY = os.environ.get("API_KEY", "lab-key-2026")
BASIC_USUARIO = os.environ.get("BASIC_USUARIO", "lab-usuario")
BASIC_CLAVE = os.environ.get("BASIC_CLAVE", "lab-clave-2026")
JWT_SECRETO = os.environ.get("JWT_SECRETO", "lab-jwt-secreto-2026").encode()
JWT_VIGENCIA = int(os.environ.get("JWT_VIGENCIA", "120"))
OAUTH_CLIENT_ID = os.environ.get("OAUTH_CLIENT_ID", "lab-cliente")
OAUTH_CLIENT_SECRET = os.environ.get("OAUTH_CLIENT_SECRET", "lab-secreto-oauth-2026")
OAUTH_VIGENCIA = int(os.environ.get("OAUTH_VIGENCIA", "300"))
REDIRECCION_VALIDA = re.compile(r"^https?://[^/?#]+/rest/oauth2-credential/callback$")
GEMINI_CLAVE = os.environ.get("GEMINI_SIM_CLAVE", "lab-gemini-2026")
GEMINI_MODELO = "gemini-lab"
GEMINI_EMBED_DIM = 3072  # dimensión por defecto de gemini-embedding-2 (S-42, ver registro-supuestos.md)
_RE_TOOL_MARCADOR = re.compile(r"\[\[TOOL:([a-zA-Z0-9_]+)\]\]")  # function calling determinista (S-45)
LIMITE_VENTANA = 10
LIMITE_MAXIMO = 5

PROVEEDORES = {
    "P-101": {"codigo": "P-101", "nombre": "Ferretería Andes", "estado": "vigente"},
    "P-102": {"codigo": "P-102", "nombre": "Transportes del Sur", "estado": "vigente"},
    "P-103": {"codigo": "P-103", "nombre": "Insumos Norte", "estado": "suspendido"},
}

ORDENES = {
    "OC-9101": {"id": "OC-9101", "proveedor": "P-101", "monto": 184500, "estado": "aprobada"},
    "OC-9102": {"id": "OC-9102", "proveedor": "P-102", "monto": 612000, "estado": "pendiente"},
}

FACTURAS = [
    {
        "id": "F-%d" % (4501 + i),
        "proveedor": ("P-101", "P-102", "P-103")[i % 3],
        "monto": 50000 + (i * 7919) % 90000,
        "estado": ("pendiente", "pagada", "observada")[i % 3],
    }
    for i in range(45)
]

EVENTOS = [
    {"id": "E-%03d" % (i + 1), "tipo": ("factura", "orden", "pago")[i % 3], "referencia": FACTURAS[i]["id"]}
    for i in range(25)
]

VENTAS = {"periodo": "semana", "ordenes": 38, "monto_total": 5420300, "moneda": "CLP"}

CERROJO = threading.Lock()
LLAMADAS_LIMITADO = []
INTENTOS_INESTABLE = {}
CODIGOS_OAUTH = {}
TOKENS_OAUTH = {}
REFRESCOS_OAUTH = {}


def b64url(datos):
    return base64.urlsafe_b64encode(datos).rstrip(b"=").decode()


def b64url_decodificar(texto):
    return base64.urlsafe_b64decode(texto + "=" * (-len(texto) % 4))


def firmar_jwt(usuario):
    ahora = int(time.time())
    cabecera = b64url(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
    carga = b64url(json.dumps({"sub": usuario, "iat": ahora, "exp": ahora + JWT_VIGENCIA}).encode())
    firma = b64url(hmac.new(JWT_SECRETO, ("%s.%s" % (cabecera, carga)).encode(), hashlib.sha256).digest())
    return "%s.%s.%s" % (cabecera, carga, firma)


def vector_simulado(texto, dimension):
    """Vector determinista a partir del texto (no es un embedding real de Gemini).

    Sirve para practicar la forma de la respuesta de embedContent y la carga a una
    tabla vectorial sin llamar a Google. El mismo texto siempre da el mismo vector.
    """
    bloque = (texto or "vacio").encode("utf-8")
    valores = []
    contador = 0
    while len(valores) < dimension:
        contador += 1
        digerido = hashlib.sha256(bloque + str(contador).encode()).digest()
        for i in range(0, len(digerido), 2):
            if len(valores) >= dimension:
                break
            par = int.from_bytes(digerido[i:i + 2], "big")
            valores.append(round((par / 65535.0) * 2 - 1, 6))
    return valores


def verificar_jwt(token):
    """Devuelve (carga, None) si es válido, o (None, mensaje de error)."""
    try:
        cabecera, carga, firma = token.split(".")
        esperada = b64url(hmac.new(JWT_SECRETO, ("%s.%s" % (cabecera, carga)).encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(firma, esperada):
            return None, "Firma del token inválida"
        datos = json.loads(b64url_decodificar(carga))
    except Exception:
        return None, "Token mal formado"
    if datos.get("exp", 0) < time.time():
        return None, "Token vencido"
    return datos, None


class Manejador(BaseHTTPRequestHandler):
    def _responder(self, codigo, cuerpo, extra=None):
        datos = json.dumps(cuerpo, ensure_ascii=False).encode("utf-8")
        self.send_response(codigo)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(datos)))
        for nombre, valor in (extra or {}).items():
            self.send_header(nombre, valor)
        self.end_headers()
        self.wfile.write(datos)

    def _html(self, codigo, texto):
        datos = texto.encode("utf-8")
        self.send_response(codigo)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(datos)))
        self.end_headers()
        self.wfile.write(datos)

    def _redirigir(self, destino):
        self.send_response(302)
        self.send_header("Location", destino)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _cuerpo(self):
        largo = int(self.headers.get("Content-Length") or 0)
        crudo = self.rfile.read(largo).decode("utf-8") if largo else ""
        tipo = self.headers.get("Content-Type", "")
        if "application/json" in tipo:
            try:
                return json.loads(crudo or "{}")
            except ValueError:
                return {}
        return {k: v[0] for k, v in parse_qs(crudo).items()}

    def _bearer(self):
        cabecera = self.headers.get("Authorization", "")
        return cabecera[7:] if cabecera.startswith("Bearer ") else None

    def _api_key_ok(self):
        if self.headers.get("X-API-Key") != API_KEY:
            self._responder(401, {"error": "API Key ausente o incorrecta"})
            return False
        return True

    def do_GET(self):
        url = urlparse(self.path)
        ruta = url.path.rstrip("/")
        consulta = {k: v[0] for k, v in parse_qs(url.query).items()}

        if ruta == "/salud":
            return self._responder(200, {"estado": "ok"})

        if ruta == "/oauth/authorize":
            return self._autorizar(consulta)

        if ruta == "/gemini-sim/v1beta/models":
            if not self._gemini_clave_ok(consulta):
                return
            return self._responder(
                200, {"models": [{"name": "models/" + GEMINI_MODELO, "supportedGenerationMethods": ["generateContent"]}]}
            )

        if ruta.startswith("/api/basic/ordenes/"):
            return self._orden_basic(ruta[len("/api/basic/ordenes/"):])

        if ruta.startswith("/api/jwt/facturas/"):
            return self._factura_jwt(ruta[len("/api/jwt/facturas/"):])

        if ruta == "/api/oauth/resumen-ventas":
            return self._resumen_oauth()

        if not self._api_key_ok():
            return

        if ruta == "/api/v1/facturas":
            return self._facturas_paginadas(consulta)
        if ruta == "/api/v1/eventos":
            return self._eventos_cursor(consulta)
        if ruta == "/api/v1/limitado":
            return self._limitado()
        if ruta.startswith("/api/v1/inestable/"):
            return self._inestable(ruta[len("/api/v1/inestable/"):], consulta)

        prefijo = "/api/v1/proveedores/"
        if not ruta.startswith(prefijo):
            return self._responder(404, {"error": "Ruta no existe"})
        codigo = ruta[len(prefijo):]
        if codigo == "P-429":
            return self._responder(429, {"error": "Demasiadas solicitudes"}, {"Retry-After": "2"})
        if codigo == "P-500":
            return self._responder(500, {"error": "Falla interna simulada"})
        proveedor = PROVEEDORES.get(codigo)
        if proveedor is None:
            return self._responder(404, {"error": "Proveedor no encontrado"})
        return self._responder(200, proveedor)

    def do_POST(self):
        ruta = urlparse(self.path).path.rstrip("/")
        if ruta == "/api/jwt/login":
            cuerpo = self._cuerpo()
            if cuerpo.get("usuario") == BASIC_USUARIO and cuerpo.get("clave") == BASIC_CLAVE:
                return self._responder(
                    200,
                    {"access_token": firmar_jwt(cuerpo["usuario"]), "token_type": "Bearer", "expires_in": JWT_VIGENCIA},
                )
            return self._responder(401, {"error": "Usuario o clave incorrectos"})
        if ruta == "/oauth/token":
            return self._token_oauth()
        if ruta.startswith("/gemini-sim/v1beta/models/") and ruta.endswith(":generateContent"):
            return self._gemini_generar(ruta, {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()})
        if ruta.startswith("/gemini-sim/v1beta/models/") and ruta.endswith(":streamGenerateContent"):
            return self._gemini_generar_stream(ruta, {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()})
        if ruta.startswith("/gemini-sim/v1beta/models/") and ruta.endswith(":embedContent"):
            return self._gemini_embeber({k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()})
        if ruta == "/api/oauth/expirar-tokens":
            if not self._api_key_ok():
                return
            with CERROJO:
                for emitido in TOKENS_OAUTH.values():
                    emitido["expira"] = 0
            return self._responder(200, {"estado": "access tokens vencidos; los refresh tokens siguen vigentes"})
        if ruta == "/api/v1/reiniciar":
            if not self._api_key_ok():
                return
            with CERROJO:
                LLAMADAS_LIMITADO.clear()
                INTENTOS_INESTABLE.clear()
            return self._responder(200, {"estado": "contadores reiniciados"})
        return self._responder(404, {"error": "Ruta no existe"})

    def _gemini_clave_ok(self, consulta):
        clave = self.headers.get("x-goog-api-key") or consulta.get("key")
        if clave != GEMINI_CLAVE:
            self._responder(
                403,
                {"error": {"code": 403, "message": "API key no valida (simulacion del laboratorio)", "status": "PERMISSION_DENIED"}},
            )
            return False
        return True

    def _gemini_extraer_pregunta(self, cuerpo):
        partes = [
            parte.get("text", "")
            for contenido in cuerpo.get("contents") or []
            for parte in contenido.get("parts") or []
        ]
        return " ".join(partes).strip()

    def _gemini_function_response(self, cuerpo):
        """Busca en el historial de contents una parte functionResponse (la respuesta
        que n8n le devuelve al modelo tras ejecutar la herramienta). Si existe, el turno
        actual es el segundo llamado de un ciclo de function calling (ver _RE_TOOL_MARCADOR)."""
        for contenido in cuerpo.get("contents") or []:
            for parte in contenido.get("parts") or []:
                if "functionResponse" in parte:
                    return parte["functionResponse"]
        return None

    def _gemini_cuerpo_respuesta(self, cuerpo, pregunta):
        """Construye el JSON de candidates/usageMetadata que comparten generateContent
        y streamGenerateContent (un AI Agent en modo toolsAgent pide la variante en flujo).

        Marcador determinista [[TOOL:nombre_funcion]] (mismo patrón que [[429]]): si el
        texto del prompt lo contiene y el historial todavia no trae una functionResponse
        para ese ciclo, el simulador responde con una parte functionCall (misma forma que
        la API real de Gemini) en vez de texto, para que el AI Agent de n8n en modo
        toolsAgent ejecute de verdad la herramienta conectada con ese nombre. Cuando el
        historial ya trae la functionResponse (la herramienta ya se ejecuto y n8n volvio a
        llamar al modelo con su resultado), el simulador cierra con una respuesta de texto
        que cita ese resultado, en vez de volver a pedir la misma funcion (ver S-45 en
        registro-supuestos.md: es una simulacion determinista de la forma, no una decision
        real del modelo)."""
        respuesta_funcion = self._gemini_function_response(cuerpo)
        marcador_tool = None if respuesta_funcion is not None else _RE_TOOL_MARCADOR.search(pregunta)
        modo_json = (cuerpo.get("generationConfig") or {}).get("responseMimeType") == "application/json"
        if respuesta_funcion is not None:
            resultado = json.dumps(respuesta_funcion.get("response"), ensure_ascii=False)[:160]
            parte_respuesta = {
                "text": "SIMULACION del laboratorio: la herramienta " + str(respuesta_funcion.get("name"))
                + " ya entrego su resultado (" + resultado + "); esta es la respuesta final del agente."
            }
        elif marcador_tool:
            parte_respuesta = {"functionCall": {"name": marcador_tool.group(1), "args": {}}}
        elif modo_json:
            parte_respuesta = {
                "text": json.dumps(
                    {"resumen": "SIMULACION: " + pregunta[:60], "prioridad": "media", "requiere_revision_humana": False},
                    ensure_ascii=False,
                )
            }
        else:
            parte_respuesta = {"text": "SIMULACION del laboratorio, no es una respuesta de Gemini. Recibido: " + pregunta[:120]}
        texto_candidato = parte_respuesta.get("text", "")
        return {
            "candidates": [{"content": {"role": "model", "parts": [parte_respuesta]}, "finishReason": "STOP", "index": 0}],
            "usageMetadata": {
                "promptTokenCount": len(pregunta.split()),
                "candidatesTokenCount": len(texto_candidato.split()),
                "totalTokenCount": len(pregunta.split()) + len(texto_candidato.split()),
            },
            "modelVersion": GEMINI_MODELO,
        }

    def _gemini_generar(self, ruta, consulta):
        if not self._gemini_clave_ok(consulta):
            return
        cuerpo = self._cuerpo()
        pregunta = self._gemini_extraer_pregunta(cuerpo)
        if not pregunta:
            return self._responder(
                400,
                {"error": {"code": 400, "message": "contents[].parts[].text es obligatorio", "status": "INVALID_ARGUMENT"}},
            )
        if "[[429]]" in pregunta:
            return self._responder(
                429,
                {"error": {"code": 429, "message": "Cuota agotada (simulacion del laboratorio)", "status": "RESOURCE_EXHAUSTED"}},
                {"Retry-After": "2"},
            )
        return self._responder(200, self._gemini_cuerpo_respuesta(cuerpo, pregunta))

    def _gemini_generar_stream(self, ruta, consulta):
        """Variante en flujo (Server-Sent Events) de generateContent.

        El nodo AI Agent de n8n, en modo toolsAgent (el que conecta herramientas), llama
        a streamGenerateContent en vez de generateContent (verificado el 09/11/2026 contra
        esta instancia: sin esta ruta, la llamada real daba 404 y el agente fallaba). El
        simulador entrega un único bloque "data:" con la respuesta completa: no reproduce
        el token a token de un streaming real (ver S-43 en registro-supuestos.md).
        """
        if not self._gemini_clave_ok(consulta):
            return
        cuerpo = self._cuerpo()
        pregunta = self._gemini_extraer_pregunta(cuerpo)
        if not pregunta:
            return self._responder(
                400,
                {"error": {"code": 400, "message": "contents[].parts[].text es obligatorio", "status": "INVALID_ARGUMENT"}},
            )
        if "[[429]]" in pregunta:
            return self._responder(
                429,
                {"error": {"code": 429, "message": "Cuota agotada (simulacion del laboratorio)", "status": "RESOURCE_EXHAUSTED"}},
                {"Retry-After": "2"},
            )
        cuerpo_respuesta = self._gemini_cuerpo_respuesta(cuerpo, pregunta)
        datos = ("data: " + json.dumps(cuerpo_respuesta, ensure_ascii=False) + "\n\n").encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(datos)))
        self.end_headers()
        self.wfile.write(datos)

    def _gemini_embeber(self, consulta):
        if not self._gemini_clave_ok(consulta):
            return
        cuerpo = self._cuerpo()
        contenido = cuerpo.get("content") or {}
        partes = [parte.get("text", "") for parte in contenido.get("parts") or []]
        texto = " ".join(partes).strip()
        if not texto:
            return self._responder(
                400,
                {"error": {"code": 400, "message": "content.parts[].text es obligatorio", "status": "INVALID_ARGUMENT"}},
            )
        configuracion = cuerpo.get("embedContentConfig") or {}
        dimension = configuracion.get("outputDimensionality") or cuerpo.get("outputDimensionality") or GEMINI_EMBED_DIM
        try:
            dimension = int(dimension)
        except (TypeError, ValueError):
            dimension = GEMINI_EMBED_DIM
        dimension = min(max(dimension, 1), GEMINI_EMBED_DIM)
        return self._responder(
            200,
            {
                "embedding": {"values": vector_simulado(texto, dimension)},
                "usageMetadata": {"promptTokenCount": len(texto.split())},
            },
        )

    def _orden_basic(self, id_orden):
        cabecera = self.headers.get("Authorization", "")
        valido = False
        if cabecera.startswith("Basic "):
            try:
                usuario, _, clave = base64.b64decode(cabecera[6:]).decode().partition(":")
                valido = hmac.compare_digest(usuario, BASIC_USUARIO) and hmac.compare_digest(clave, BASIC_CLAVE)
            except Exception:
                valido = False
        if not valido:
            return self._responder(
                401, {"error": "Usuario o clave incorrectos"}, {"WWW-Authenticate": 'Basic realm="laboratorio"'}
            )
        orden = ORDENES.get(id_orden)
        if orden is None:
            return self._responder(404, {"error": "Orden no encontrada"})
        return self._responder(200, orden)

    def _factura_jwt(self, id_factura):
        token = self._bearer()
        if token is None:
            return self._responder(401, {"error": "Falta el token Bearer"})
        _, error = verificar_jwt(token)
        if error:
            return self._responder(401, {"error": error})
        for factura in FACTURAS:
            if factura["id"] == id_factura:
                return self._responder(200, factura)
        return self._responder(404, {"error": "Factura no encontrada"})

    def _facturas_paginadas(self, consulta):
        try:
            pagina = max(int(consulta.get("page", 1)), 1)
            por_pagina = min(max(int(consulta.get("per_page", 10)), 1), 20)
        except ValueError:
            return self._responder(400, {"error": "page y per_page deben ser números enteros"})
        total = len(FACTURAS)
        total_paginas = -(-total // por_pagina)
        inicio = (pagina - 1) * por_pagina
        return self._responder(
            200,
            {
                "datos": FACTURAS[inicio:inicio + por_pagina],
                "pagina": pagina,
                "por_pagina": por_pagina,
                "total": total,
                "total_paginas": total_paginas,
            },
        )

    def _eventos_cursor(self, consulta):
        try:
            inicio = int(b64url_decodificar(consulta["cursor"]).decode()) if consulta.get("cursor") else 0
            limite = min(max(int(consulta.get("limit", 10)), 1), 20)
        except (ValueError, UnicodeDecodeError):
            return self._responder(400, {"error": "Cursor inválido"})
        fin = inicio + limite
        siguiente = b64url(str(fin).encode()) if fin < len(EVENTOS) else None
        return self._responder(200, {"datos": EVENTOS[inicio:fin], "siguiente_cursor": siguiente})

    def _limitado(self):
        with CERROJO:
            ahora = time.time()
            LLAMADAS_LIMITADO[:] = [t for t in LLAMADAS_LIMITADO if ahora - t < LIMITE_VENTANA]
            if len(LLAMADAS_LIMITADO) >= LIMITE_MAXIMO:
                espera = int(LIMITE_VENTANA - (ahora - LLAMADAS_LIMITADO[0])) + 1
                return self._responder(
                    429,
                    {"error": "Límite de %d solicitudes por %d segundos" % (LIMITE_MAXIMO, LIMITE_VENTANA)},
                    {"Retry-After": str(espera)},
                )
            LLAMADAS_LIMITADO.append(ahora)
            restantes = LIMITE_MAXIMO - len(LLAMADAS_LIMITADO)
        return self._responder(
            200, {"estado": "ok", "restantes": restantes}, {"X-RateLimit-Remaining": str(restantes)}
        )

    def _inestable(self, id_recurso, consulta):
        try:
            fallas = int(consulta.get("fallas", 2))
        except ValueError:
            fallas = 2
        with CERROJO:
            intento = INTENTOS_INESTABLE.get(id_recurso, 0) + 1
            INTENTOS_INESTABLE[id_recurso] = intento
        if intento <= fallas:
            return self._responder(503, {"error": "Servicio no disponible", "intento": intento})
        return self._responder(200, {"id": id_recurso, "estado": "ok", "intento": intento})

    def _autorizar(self, consulta):
        if consulta.get("response_type") != "code" or consulta.get("client_id") != OAUTH_CLIENT_ID:
            return self._responder(400, {"error": "invalid_client"})
        destino = consulta.get("redirect_uri", "")
        if not REDIRECCION_VALIDA.match(destino):
            return self._responder(400, {"error": "redirect_uri no permitida", "detalle": "debe terminar en /rest/oauth2-credential/callback"})
        scope = consulta.get("scope", "")
        decision = consulta.get("decision")
        if decision is None:
            return self._html(200, self._pantalla_consentimiento(consulta, scope))
        separador = "&" if "?" in destino else "?"
        parametros = {}
        if consulta.get("state"):
            parametros["state"] = consulta["state"]
        if decision != "allow":
            parametros["error"] = "access_denied"
            return self._redirigir(destino + separador + urlencode(parametros))
        codigo = secrets.token_urlsafe(16)
        with CERROJO:
            CODIGOS_OAUTH[codigo] = {"redirect_uri": destino, "scope": scope, "expira": time.time() + 120}
        parametros["code"] = codigo
        return self._redirigir(destino + separador + urlencode(parametros))

    def _pantalla_consentimiento(self, consulta, scope):
        base = {k: v for k, v in consulta.items() if k != "decision"}
        permitir = html.escape("/oauth/authorize?" + urlencode(dict(base, decision="allow")))
        rechazar = html.escape("/oauth/authorize?" + urlencode(dict(base, decision="deny")))
        permisos = "".join("<li><code>%s</code></li>" % html.escape(s) for s in scope.split()) or "<li>(ninguno)</li>"
        return (
            "<!doctype html><html lang='es'><head><meta charset='utf-8'><title>Autorizar acceso</title>"
            "<style>body{font-family:sans-serif;max-width:32rem;margin:3rem auto;padding:0 1rem}"
            "a.b{display:inline-block;padding:.6rem 1.2rem;margin-right:.6rem;border-radius:.3rem;text-decoration:none;color:#fff}"
            ".si{background:#1a7f37}.no{background:#8c2f2f}</style></head><body>"
            "<h1>Portal de Calbuco (laboratorio)</h1>"
            "<p>La aplicación <strong>%s</strong> pide permiso para actuar con la cuenta ficticia "
            "<strong>analista@calbuco.example</strong> y acceder a:</p><ul>%s</ul>"
            "<p><a class='b si' href='%s'>Autorizar</a><a class='b no' href='%s'>Rechazar</a></p>"
            "<p><small>Servidor de práctica del curso: no es un servicio real.</small></p></body></html>"
            % (html.escape(consulta.get("client_id", "")), permisos, permitir, rechazar)
        )

    def _credenciales_cliente(self, cuerpo):
        cabecera = self.headers.get("Authorization", "")
        if cabecera.startswith("Basic "):
            try:
                id_cliente, _, clave = base64.b64decode(cabecera[6:]).decode().partition(":")
                return id_cliente, clave
            except Exception:
                return None, None
        return cuerpo.get("client_id"), cuerpo.get("client_secret")

    def _emitir_token(self, scope):
        acceso = secrets.token_urlsafe(24)
        refresco = secrets.token_urlsafe(24)
        with CERROJO:
            TOKENS_OAUTH[acceso] = {"expira": time.time() + OAUTH_VIGENCIA, "scope": scope}
            REFRESCOS_OAUTH[refresco] = scope
        return {
            "access_token": acceso,
            "token_type": "Bearer",
            "expires_in": OAUTH_VIGENCIA,
            "refresh_token": refresco,
            "scope": scope,
        }

    def _token_oauth(self):
        cuerpo = self._cuerpo()
        id_cliente, clave = self._credenciales_cliente(cuerpo)
        if id_cliente != OAUTH_CLIENT_ID or clave != OAUTH_CLIENT_SECRET:
            return self._responder(401, {"error": "invalid_client"})
        tipo = cuerpo.get("grant_type")
        if tipo == "authorization_code":
            with CERROJO:
                emitido = CODIGOS_OAUTH.pop(cuerpo.get("code", ""), None)
            if emitido is None or emitido["expira"] < time.time():
                return self._responder(400, {"error": "invalid_grant"})
            if emitido["redirect_uri"] != cuerpo.get("redirect_uri"):
                return self._responder(400, {"error": "invalid_grant", "detalle": "redirect_uri distinta"})
            return self._responder(200, self._emitir_token(emitido["scope"]))
        if tipo == "refresh_token":
            with CERROJO:
                scope = REFRESCOS_OAUTH.pop(cuerpo.get("refresh_token", ""), None)
            if scope is None:
                return self._responder(400, {"error": "invalid_grant"})
            return self._responder(200, self._emitir_token(scope))
        if tipo == "client_credentials":
            return self._responder(200, self._emitir_token(cuerpo.get("scope", "")))
        return self._responder(400, {"error": "unsupported_grant_type"})

    def _resumen_oauth(self):
        token = self._bearer()
        with CERROJO:
            emitido = TOKENS_OAUTH.get(token)
        if token is None or emitido is None:
            return self._responder(401, {"error": "Token OAuth ausente o desconocido"})
        if emitido["expira"] < time.time():
            return self._responder(401, {"error": "Token vencido"})
        if "ventas.leer" not in emitido["scope"].split():
            return self._responder(403, {"error": "insufficient_scope", "requiere": "ventas.leer"})
        return self._responder(200, VENTAS)

    def log_message(self, formato, *args):
        print("%s %s" % (self.command, self.path), flush=True)


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8080), Manejador).serve_forever()
