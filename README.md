# Agente de aprobaciones de Finanzas · Distribuidora Calbuco (caso B)

Proyecto final del bootcamp «Construcción de Agentes IA y Automatización de Tareas» (Skillnest y Banco de Chile).
Autora: Evelyn Álvarez Vásquez. Diciembre de 2026.

Todos los datos son ficticios: folios F-801 a F-812 y proveedores P-101 a P-103, P-429 y P-500.

## 1. Descripción

Distribuidora Calbuco recibe cerca de 220 documentos al mes que superan $500.000 y necesitan la decisión de Finanzas. Hoy una analista avisa por correo, espera unos dos días hábiles y busca la respuesta a mano. Nadie sabe con certeza qué documentos siguen pendientes, y un mismo aviso puede registrarse dos veces.

Este agente, construido en n8n, recibe cada aviso, consulta o decisión por un webhook protegido con token y:

- verifica al proveedor en la API del laboratorio, con hasta tres intentos;
- busca en una base de conocimiento (PostgreSQL con pgvector) los dos documentos más parecidos al mensaje, con vectores de Gemini;
- deja que un agente con Gemini clasifique el mensaje y consulte el registro de pendientes;
- aplica reglas fijas de derivación, de modo que la IA nunca aprueba ni rechaza un pago;
- guarda cada caso, cada pendiente y cada falla con el número de ejecución de n8n.

| Regla | Cuándo se cumple | Qué hace |
|---|---|---|
| R0 | No se pudo verificar al proveedor (500 o 429 tras 3 intentos, 401, 404) | Registra la falla y deriva a la analista (con 401, también a TI) |
| R1 | El monto viene vacío o con texto | Deriva a la analista sin avisar a Finanzas |
| R2 | Parece una decisión, pero no llegó por el canal interno de Finanzas | Deriva a la analista sin cambiar el estado |
| D1 | Decisión de Finanzas por el canal interno | La registra en el pendiente, con quién y cuándo |
| R5 | El proveedor no está vigente | Deriva a la analista |
| R3 | El monto supera $500.000 | Abre un solo pendiente y deriva a la Jefatura de Finanzas |
| R6 | Monto válido de hasta $500.000 | Sigue el proceso normal, sin Finanzas |
| R4 | Ninguna regla aplica y la similitud es menor que 0,62 | Deriva a la analista para que revise |
| (ninguna) | Ninguna regla aplica y la similitud es de 0,62 o más | Respuesta automática |

## 2. Diagrama

![Arquitectura construida](docs/figuras/Figura5_arquitectura_construida.png)

La carpeta [docs/figuras](docs/figuras) tiene también el proceso actual, el proceso propuesto en BPMN, la arquitectura planeada y el modelo de datos. El flujo completo en n8n se ve en [docs/capturas/G1_flujo_completo_agente.jpg](docs/capturas/G1_flujo_completo_agente.jpg).

Servicios (archivo `docker-compose.yml`):

| Servicio | Puerto en el equipo | Para qué |
|---|---|---|
| n8n 2.44.6 | 5690 | Los cuatro workflows |
| postgres | (interno) | Datos propios de n8n |
| pgvector | 15432 | Base `lab_rag`: pendientes, derivaciones, fallas y conocimiento |
| api-lab | 5691 | API de proveedores del laboratorio y simulador de Gemini |

Workflows (carpetas `workflows/gemini` y `workflows/simulador`, con los mismos cuatro archivos):

| Archivo | Nombre en n8n | Para qué |
|---|---|---|
| agente.json | Calbuco B · Agente de aprobaciones | Webhook `/calbuco-aprobaciones`, 33 nodos |
| carga.json | Calbuco B · Carga de la base de conocimiento | Webhook `/calbuco-cargar`: calcula los vectores de los cuatro documentos |
| errores.json | Calbuco B · Registro de errores | Error Workflow: guarda en `fallas` lo que falle fuera de las rutas previstas |
| mediciones.json | Calbuco B · Mediciones | Webhooks `/calbuco-calibrar` y `/calbuco-comparar-prompts` |

## 3. Instalación

Requisitos: Windows 10 u 11 con Docker Desktop encendido y Git. Deben estar libres los puertos 5690, 5691 y 15432. Si el laboratorio del curso está encendido en el mismo equipo, hay que apagarlo antes, porque usa esos mismos puertos.

Hay dos variantes:

- **gemini**: usa Gemini real. Necesita una clave gratuita de Google AI Studio (https://aistudio.google.com/apikey).
- **simulador**: no necesita clave. Funciona igual, pero sus similitudes no son semánticas, así que las preguntas (F5 y F7) terminan en R4 en vez de respuesta automática.

Los comandos van en el **Símbolo del sistema (cmd)**, no en PowerShell, dentro de la carpeta del proyecto y en este orden:

| Paso | Comando | Resultado esperado |
|---|---|---|
| 1. Descargar el proyecto | `git clone https://github.com/evelyntec/calbuco-agente-aprobaciones.git`<br>`cd calbuco-agente-aprobaciones` | La carpeta del proyecto |
| 2. Crear el archivo de entorno | `copy env.ejemplo .env` | `1 archivo(s) copiado(s).` |
| 3. Encender los servicios | `docker compose up -d` | Cuatro contenedores en marcha |
| 4. Comprobar n8n y la API | `curl.exe http://localhost:5690/healthz`<br>`curl.exe http://localhost:5691/salud` | `{"status":"ok"}` y `{"estado": "ok"}` |
| 5. Crear la cuenta de n8n | `start http://localhost:5690` | Se crea la cuenta de propietaria con datos de prueba |
| 6. Crear las tablas | `docker compose exec -T pgvector psql -U lab -d lab_rag -v ON_ERROR_STOP=1 < schema.sql` | `CREATE EXTENSION`, `CREATE TABLE`, `INSERT 0 2`, sin errores |
| 7. Importar las credenciales | `docker compose cp credenciales\credenciales_ejemplo.json n8n:/tmp/cred.json`<br>`docker compose exec -T n8n n8n import:credentials --input=/tmp/cred.json` | `Successfully imported 5 credentials.` |
| 8. Elegir la variante | `set V=gemini` o `set V=simulador` | Con gemini: en n8n, **Credentials › Gemini real**, pegar la clave en **API Key** y guardar |
| 9. Importar los workflows | `docker compose cp workflows\%V% n8n:/tmp/flujos`<br>`docker compose exec -T n8n n8n import:workflow --separate --input=/tmp/flujos` | `Successfully imported 4 workflows.` |
| 10. Publicar y reiniciar | `for %i in (CalbucoBErrores1 CalbucoBCarga001 CalbucoBAgente01 CalbucoBMedicion) do docker compose exec -T n8n n8n publish:workflow --id=%i`<br>`docker compose restart n8n` | `Publishing workflow with ID: …` cuatro veces. Esperar unos 30 segundos después del reinicio |
| 11. Cargar la base de conocimiento | `set TOKEN=cambiar-este-token`<br>`curl.exe -s -X POST -H "X-Calbuco-Token: %TOKEN%" -H "Content-Type: application/json" -d "{}" http://localhost:5690/webhook/calbuco-cargar` | Cuatro documentos, cada uno con `"dimensiones":768` |
| 12. Prueba de humo | `curl.exe -s -H "X-Calbuco-Token: %TOKEN%" -H "Content-Type: application/json" --data-binary @pruebas\F3_supera_umbral_F806.json http://localhost:5690/webhook/calbuco-aprobaciones` | `"derivado_a":"Jefatura de Finanzas"`, regla R3 y un `ejecucion_id` |

Si el paso 11 responde `Cannot POST`, n8n todavía está activando los webhooks: hay que esperar unos segundos y repetirlo.

Para usarlo de verdad, se cambia el valor de la credencial **Token webhook Calbuco** en n8n y se usa ese mismo valor en `%TOKEN%`.

**Acceso desde fuera del equipo (opcional).** Se usa ngrok con una cuenta gratuita, que trae un dominio fijo (`<dominio>.ngrok-free.dev`, en dashboard.ngrok.com › Domains). El authtoken se guarda solo en el equipo, nunca en el repositorio.

```
ngrok config add-authtoken <authtoken>
ngrok http 5690 --url https://<dominio>.ngrok-free.dev
```

La ventana debe quedar abierta y mostrar `Session Status online` y `Forwarding ... -> http://localhost:5690`. La misma petición del paso 12 funciona cambiando `http://localhost:5690` por `https://<dominio>.ngrok-free.dev`. Si se quiere que n8n muestre esa dirección en sus webhooks, se copia en `URL_PUBLICA` dentro de `.env` (terminada en `/`) y se aplica con `docker compose up -d`.

Dirección usada en la demostración: `https://aptly-surround-moneybags.ngrok-free.dev`. Prueba del 16-12-2026 a las 15:50: sin token respondió 403 y con token 200 en 6 segundos (ejecución 48). Fuera de las demostraciones, el túnel se mantiene apagado.

## 4. Uso

Un sistema de Adquisiciones, Postman o curl envía un POST en JSON al webhook, con la cabecera `X-Calbuco-Token`:

| Campo | Ejemplo | Para qué sirve |
|---|---|---|
| folio | F-806 | Identifica la factura |
| proveedor | P-102 | Con el folio, identifica el pendiente |
| monto | $500.001 | Se limpia y se compara con el umbral |
| mensaje | Aviso de factura F-806 de P-102 por $500.001. | Texto que lee el agente |
| canal | correo o interno_finanzas | Solo interno_finanzas respalda una decisión |
| remitente | recepcion de documentos | Queda en el registro del caso |

La respuesta trae `ejecucion_id`, `derivado_a`, `regla`, `motivo`, `similitud_max`, `umbral_similitud`, `documentos_usados`, `pendiente_id` y `respuesta_agente`. Si hubo una falla, también sus datos. El mismo `ejecucion_id` aparece en la pestaña **Executions** de n8n y en las tablas `derivaciones` y `fallas`.

**Pruebas.** La carpeta `pruebas` tiene un archivo por prueba. Para enviarlas todas:

```
for %f in (pruebas\F*.json pruebas\E1*.json pruebas\E2*.json pruebas\E3*.json pruebas\E4*.json pruebas\E5*.json) do curl.exe -s -H "X-Calbuco-Token: %TOKEN%" -H "Content-Type: application/json" --data-binary @%f http://localhost:5690/webhook/calbuco-aprobaciones
```

E6 (clave de la API incorrecta), E7 (sin token), E8 (base de datos detenida) y E9 (mensaje vacío) se preparan aparte: E6 cambiando la credencial **API Lab Calbuco**, E7 sin la cabecera, E8 con `docker compose stop pgvector` (después, `docker compose start pgvector`).

| Prueba | Qué comprueba | Resultado esperado |
|---|---|---|
| F1 | Monto de $320.000 | R6, proceso normal |
| F2 | Monto de $500.000 exactos | R6: no supera el umbral |
| F3 | Monto de $500.001 | R3, Jefatura de Finanzas, pendiente nuevo |
| F4 | F3 repetido | Aviso repetido: no abre otro pendiente |
| F5 | Consulta de estado de F-802 | El agente consulta el registro y cita el estado |
| F6 | «Aprobado» por el canal interno | D1: decisión registrada |
| F7 | Pregunta natural sobre duplicados | Respuesta automática (con Gemini) |
| E1 | Monto «quinientos y tantos» | R1 |
| E2 | «Aprobado» desde un correo externo | R2, el estado no cambia |
| E3 | Proveedor suspendido (P-103) | R5 |
| E4 | La API responde 500 (P-500) | 3 intentos, R0, falla transitoria |
| E5 | La API responde 429 (P-429) | 3 intentos, R0, falla transitoria |
| E6 | Clave de API incorrecta | 1 intento, R0, aviso a TI, falla de configuración |
| E7 | Sin token | HTTP 403 |
| E8 | Base de datos detenida | Error y ejecución marcada con error |
| E9 | Mensaje vacío | Error; el Error Workflow guarda la falla |

Los resultados del 16 de diciembre de 2026 con Gemini, con sus números de ejecución, están en el registro de pruebas del proyecto y en [docs/capturas](docs/capturas).

**Revisar el registro.**

```
docker compose exec pgvector psql -U lab -d lab_rag -c "SELECT folio, proveedor, estado, decidido_por FROM pendientes;"
docker compose exec pgvector psql -U lab -d lab_rag -c "SELECT ejecucion_id, folio, derivado_a, regla FROM derivaciones ORDER BY id;"
docker compose exec pgvector psql -U lab -d lab_rag -c "SELECT ejecucion_id, folio, codigo, intentos, categoria FROM fallas ORDER BY id;"
```

Al final de `schema.sql` vienen comentadas otras consultas de revisión (A a E).

**Mediciones.** `pruebas\medicion` tiene las 14 preguntas de calibración (C01 a C14) y los mensajes para comparar el prompt v1 con el v2 (P1 a P3). Se envían a `/webhook/calbuco-calibrar` y `/webhook/calbuco-comparar-prompts` con el mismo token.

**Apagar.** `docker compose stop` detiene los servicios sin borrar los datos; `docker compose up -d` los vuelve a encender.

## 5. Limitaciones

- El umbral de similitud (0,62) se calibró con solo 14 preguntas escritas por la autora: 8 pertinentes (0,66 a 0,81) y 6 ajenas (0,51 a 0,58). El margen es de unas 0,04; hay que recalibrarlo con casos reales.
- Gemini se usa en su nivel gratuito: tiene cuotas, a veces responde 503 por alta demanda y Google puede usar lo enviado para mejorar sus productos. Por eso solo se usan datos ficticios; con datos reales se necesitaría el nivel pagado.
- El texto del agente puede equivocarse (en F5 escribió «monto ilegible»; en E3 no mencionó la suspensión). Las decisiones las toman las reglas fijas, no el texto.
- Algunas respuestas son lentas: F5 tardó 154 segundos.
- Si la base de datos está detenida (E8), el Error Workflow no puede guardar la falla en la tabla: queda solo en las ejecuciones de n8n.
- La derivación queda registrada, pero nadie recibe un aviso; tampoco hay recordatorios a los dos días hábiles.
- Depende de que el equipo y, para el acceso externo, el túnel estén encendidos.

## Seguridad

- Las claves viven solo en las credenciales de n8n. Los JSON de `workflows` llevan el nombre de cada credencial, nunca su valor.
- `credenciales/credenciales_ejemplo.json` trae solo los valores de prueba del laboratorio del curso, un token de ejemplo que hay que cambiar y la credencial «Gemini real» sin clave.
- `.env` y la carpeta `secretos` están en `.gitignore`.

## Uso de inteligencia artificial

Se usó Claude (Anthropic) como asistente para ordenar ideas, redactar borradores, generar el código del laboratorio y revisar los textos. Las decisiones de diseño, la ejecución de las pruebas y la verificación de cada resultado son de la autora. Gemini (Google) es un componente del sistema, no una ayuda de redacción.
