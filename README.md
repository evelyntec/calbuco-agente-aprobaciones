# Agente de aprobaciones de Finanzas · Distribuidora Calbuco (caso B)

Proyecto final del bootcamp «Construcción de Agentes IA y Automatización de Tareas» (Skillnest y Banco de Chile).
Autora: Evelyn Álvarez Vásquez. Diciembre de 2026.

Todos los datos son ficticios: folios F-801 a F-899, proveedores P-101 a P-103, P-429, P-500 y P-999, y correos `@calbuco.test`.

## Orden de lectura

| # | Qué leer | Dónde | Para qué |
|---|---|---|---|
| 1 | Video de presentación (8 min) | *YouTube (no listado); el enlace se envía por correo a los docentes* | Ver el caso, la demo y los resultados |
| 2 | Informe técnico | [Google Docs](https://docs.google.com/document/d/1uy9nBHeFCMv23MpBfovFqSlvNuWgh1mRSyMThVt9njw/edit) | Diseño, decisiones, pruebas y limitaciones |
| 3 | Este README | aquí | Qué hace el agente y cómo instalarlo paso a paso |
| 4 | Resultados de las 52 pruebas | [pruebas/resultados/2026-12-18_final_resumen.txt](pruebas/resultados/2026-12-18_final_resumen.txt) | Porcentaje correcto por categoría y casos que derivaron a una persona |
| 5 | Registro de pruebas | [Google Sheets](https://docs.google.com/spreadsheets/d/1QHY4S8UpvX6DhYOdR5jwoEroEJXr0P4oEpS3HBS4xVs/edit) | Cada prueba con su número de ejecución |
| 6 | Capturas | [docs/capturas](docs/capturas) | Nombre = prueba + ejecución + qué muestra |
| 7 | Backlog de 16 componentes | [Google Sheets](https://docs.google.com/spreadsheets/d/1LREmQIbkWw0w9uh22lfhQVmQL5JYkT-NCWf3lVdA7iw/edit) | Estado, definición de terminado y evidencia de cada componente |
| 8 | Presentación de apoyo | [Google Slides](https://docs.google.com/presentation/d/1ExfSM5D44W5CsytKz8QH-mp5E7pzfPh8JYpv-qSGQmw/edit) | Resumen visual del caso, resultados y anexos |

## 1. Descripción

Distribuidora Calbuco recibe cerca de 220 documentos al mes que superan $500.000 y necesitan la decisión de Finanzas. Hoy una analista avisa por correo, espera unos dos días hábiles y busca la respuesta a mano. Nadie sabe con certeza qué documentos siguen pendientes, y un mismo aviso puede registrarse dos veces.

Este agente, construido en n8n, recibe cada aviso, consulta o decisión por un webhook protegido con token y:

- verifica al proveedor en la API del laboratorio, con hasta tres intentos;
- busca en una base de conocimiento (PostgreSQL con pgvector) los tres documentos más parecidos al mensaje, con vectores de Gemini;
- deja que un agente con Gemini clasifique el mensaje, responda cada pregunta por separado y consulte el registro de pendientes;
- recuerda la conversación: los últimos 6 mensajes (memoria del agente) y el último folio y proveedor (memoria de datos), si el canal envía `conversacion_id`;
- aplica reglas fijas de derivación, de modo que la IA nunca aprueba ni rechaza un pago;
- **avisa por correo a quien debe actuar**: a la Jefatura de Finanzas con botones Aprobar y Rechazar, y a la analista en cada derivación. El botón actualiza el pendiente y avisa a la analista; sin respuesta en 2 días llega un recordatorio, y tras 3 el caso vuelve a la analista;
- guarda cada caso, cada pendiente, cada aviso y cada falla con el número de ejecución de n8n.

| Regla | Cuándo se cumple | Qué hace |
|---|---|---|
| R0 | No se pudo verificar al proveedor (500 o 429 tras 3 intentos, 401, 404) | Registra la falla y deriva a la analista (con 401, también a TI) |
| R1 | El monto viene vacío o con texto | Deriva a la analista sin avisar a Finanzas |
| R2 | El mensaje afirma una decisión (aprobado, apruebo, rechazada…), pero no llegó por el canal interno de Finanzas, o llegó por ese canal negada («no está aprobado»), ambigua, sin el nombre de quien decide o sin fecha | Deriva a la analista sin cambiar el estado, con el motivo exacto. Una pregunta como «¿quién puede aprobarla?» no cuenta |
| D1 | Decisión clara de Finanzas por el canal interno, con nombre y fecha (RF-04) | La registra en el pendiente, con quién y cuándo, y avisa a la analista |
| D2 | Finanzas aprieta Aprobar o Rechazar en el correo de aviso (ocurre después de R3, cuando la persona responde) | Registra la decisión en el pendiente (botón firmado, con fecha y hora) y avisa a la analista |
| R5 | El proveedor no está vigente | Deriva a la analista |
| R3 | El monto supera $500.000 | Abre un solo pendiente y envía a la Jefatura de Finanzas el correo con los botones |
| R6 | Monto válido de hasta $500.000 | Sigue el proceso normal, sin Finanzas |
| R4 | Ninguna regla aplica y la similitud es menor que 0,62 | Deriva a la analista para que revise |
| (ninguna) | Ninguna regla aplica y la similitud es de 0,62 o más | Respuesta automática |

## 2. Diagrama

![Arquitectura construida](docs/figuras/Figura5_arquitectura_construida.png)

El correo de aviso con los botones Aprobar y Rechazar está en [docs/figuras/Figura6_correo_aviso_botones.png](docs/figuras/Figura6_correo_aviso_botones.png). La carpeta [docs/figuras](docs/figuras) tiene también el proceso actual, el proceso propuesto en BPMN, la arquitectura planeada y el modelo de datos. El flujo completo en n8n se ve en [docs/capturas/G1_flujo_completo_agente.jpg](docs/capturas/G1_flujo_completo_agente.jpg).

Servicios (archivo `docker-compose.yml`):

| Servicio | Puerto en el equipo | Para qué |
|---|---|---|
| n8n 2.44.6 | 5690 | Los cuatro workflows |
| postgres | (interno) | Datos propios de n8n |
| pgvector | 15432 | Base `lab_rag`: pendientes, derivaciones, fallas y conocimiento |
| api-lab | 5691 | API de proveedores del laboratorio y simulador de Gemini |
| mailpit | 5692 | Buzón de laboratorio: recibe los avisos por correo y los muestra en http://localhost:5692 (nada sale a internet) |

Workflows (carpetas `workflows/gemini` y `workflows/simulador`, con los mismos cuatro archivos):

| Archivo | Nombre en n8n | Para qué |
|---|---|---|
| agente.json | Calbuco B · Agente de aprobaciones | Webhook `/calbuco-aprobaciones`, 51 nodos (incluye memoria y avisos por correo) |
| carga.json | Calbuco B · Cargar base de conocimiento | Webhook `/calbuco-cargar`: calcula los vectores de los cuatro documentos |
| errores.json | Calbuco B · Registro de errores | Error Workflow: guarda en `fallas` lo que falle fuera de las rutas previstas |
| mediciones.json | Calbuco B · Mediciones | Webhooks `/calbuco-calibrar` y `/calbuco-comparar-prompts` (prompts v1, v2 y v3) |

## 3. Instalación

Requisitos: Windows 10 u 11 con Docker Desktop encendido y Git, o Linux con Docker y Git (ver «Instalación en Linux» más abajo). Deben estar libres los puertos 5690, 5691, 5692 y 15432. Si el laboratorio del curso está encendido en el mismo equipo, hay que apagarlo antes, porque usa esos mismos puertos.

Hay dos variantes:

- **gemini**: usa Gemini real. Necesita una clave gratuita de Google AI Studio (https://aistudio.google.com/apikey).
- **simulador**: no necesita clave. Funciona igual, pero sus similitudes no son semánticas, así que las preguntas (F5 y F7) terminan en R4 en vez de respuesta automática.

Los comandos van en el **Símbolo del sistema (cmd)**, no en PowerShell, dentro de la carpeta del proyecto y en este orden:

| Paso | Comando | Resultado esperado |
|---|---|---|
| 1. Descargar el proyecto | `git clone https://github.com/evelyntec/calbuco-agente-aprobaciones.git`<br>`cd calbuco-agente-aprobaciones` | La carpeta del proyecto |
| 2. Crear el archivo de entorno | `copy env.ejemplo .env` | `1 archivo(s) copiado(s).` |
| 3. Encender los servicios | `docker compose up -d` | Cinco contenedores en marcha |
| 4. Comprobar n8n y la API | `curl.exe http://localhost:5690/healthz`<br>`curl.exe http://localhost:5691/salud` | `{"status":"ok"}` y `{"estado": "ok"}` |
| 5. Crear la cuenta de n8n | `start http://localhost:5690` | Se crea la cuenta de propietaria con datos de prueba |
| 6. Crear las tablas | `docker compose exec -T pgvector psql -U lab -d lab_rag -v ON_ERROR_STOP=1 < schema.sql` | `CREATE EXTENSION`, `CREATE TABLE`, `INSERT 0 2`, sin errores |
| 7. Importar las credenciales | `docker compose cp credenciales\credenciales_ejemplo.json n8n:/tmp/cred.json`<br>`docker compose exec -T n8n n8n import:credentials --input=/tmp/cred.json` | `Successfully imported 6 credentials.` |
| 8. Elegir la variante | `set V=gemini` o `set V=simulador` | Con gemini: en n8n, **Credentials › Gemini real**, pegar la clave en **API Key** y guardar |
| 9. Importar los workflows | `docker compose cp workflows\%V% n8n:/tmp/flujos`<br>`docker compose exec -T n8n n8n import:workflow --separate --input=/tmp/flujos` | `Successfully imported 4 workflows.` |
| 10. Publicar y reiniciar | `for %i in (CalbucoBErrores1 CalbucoBCarga001 CalbucoBAgente01 CalbucoBMedicion) do docker compose exec -T n8n n8n publish:workflow --id=%i`<br>`docker compose restart n8n` | `Publishing workflow with ID: …` cuatro veces. Esperar unos 30 segundos después del reinicio |
| 11. Cargar la base de conocimiento | `set TOKEN=cambiar-este-token`<br>`curl.exe -s -X POST -H "X-Calbuco-Token: %TOKEN%" -H "Content-Type: application/json" -d "{}" http://localhost:5690/webhook/calbuco-cargar` | Cuatro documentos, cada uno con `"dimensiones":768` |
| 12. Prueba de humo | `curl.exe -s -H "X-Calbuco-Token: %TOKEN%" -H "Content-Type: application/json" --data-binary @pruebas\F3_supera_umbral_F806.json http://localhost:5690/webhook/calbuco-aprobaciones` | `"derivado_a":"Jefatura de Finanzas"`, regla R3 y un `ejecucion_id` |

Después del paso 12, el correo para la Jefatura aparece en http://localhost:5692 con los botones **Aprobar** y **Rechazar**.

Si el paso 11 responde `Cannot POST`, n8n todavía está activando los webhooks: hay que esperar unos segundos y repetirlo.

Para usarlo de verdad, se cambia el valor de la credencial **Token webhook Calbuco** en n8n y se usa ese mismo valor en `%TOKEN%`.

En los pasos 7, 9 y 10, n8n escribe «Error tracking disabled because this release is older than 6 weeks». Es un aviso de n8n, no un error.

### Instalación en Linux

Probada el 18-12-2026 en Linux Mint 22.3 (basado en Ubuntu 24.04), en un equipo sin Docker: unos 26 minutos en total. Los comandos van en la **Terminal**. Para pegar, Ctrl + Shift + V.

Instalar Docker, Compose, Git y curl (una sola vez), dar permiso al usuario y volver a iniciar sesión:

```
sudo apt update && sudo apt install -y docker.io docker-compose-v2 git curl
sudo usermod -aG docker $USER
```

Después de volver a entrar, `docker run --rm hello-world` debe responder «Hello from Docker!». Los pasos del proyecto son los mismos de la tabla:

```
git clone https://github.com/evelyntec/calbuco-agente-aprobaciones.git
cd calbuco-agente-aprobaciones
cp env.ejemplo .env
docker compose up -d
curl http://localhost:5690/healthz; echo; curl http://localhost:5691/salud; echo
```

Abrir http://localhost:5690 en el navegador y crear la cuenta con datos de prueba. Luego:

```
docker compose exec -T pgvector psql -U lab -d lab_rag -v ON_ERROR_STOP=1 < schema.sql
docker compose cp credenciales/credenciales_ejemplo.json n8n:/tmp/cred.json
docker compose exec -T n8n n8n import:credentials --input=/tmp/cred.json
V=simulador
docker compose cp workflows/$V n8n:/tmp/flujos
docker compose exec -T n8n n8n import:workflow --separate --input=/tmp/flujos
for i in CalbucoBErrores1 CalbucoBCarga001 CalbucoBAgente01 CalbucoBMedicion; do docker compose exec -T n8n n8n publish:workflow --id=$i; done
docker compose restart n8n
```

Con `V=gemini` hay que pegar la clave en **Credentials › Gemini real** antes de importar los workflows. Después de esperar unos 30 segundos:

```
TOKEN=cambiar-este-token
curl -s -X POST -H "X-Calbuco-Token: $TOKEN" -H "Content-Type: application/json" -d "{}" http://localhost:5690/webhook/calbuco-cargar; echo
curl -s -H "X-Calbuco-Token: $TOKEN" -H "Content-Type: application/json" --data-binary @pruebas/F3_supera_umbral_F806.json http://localhost:5690/webhook/calbuco-aprobaciones; echo
```

Resultado de la prueba del 18-12-2026: 5 contenedores en marcha, 6 credenciales y 4 workflows importados, 4 documentos de 768 dimensiones, F3 derivada a la Jefatura de Finanzas con R3 y, al apretar **Aprobar** en Mailpit, el correo «F-806 · Aprobado por Finanzas» para la analista. Capturas en `docs/capturas/L1_linux_mint_prueba_de_humo.png` y `docs/capturas/L2_linux_mint_mailpit_aprobado.png`.

### Acceso desde fuera del equipo (opcional)

Se usa ngrok con una cuenta gratuita, que trae un dominio fijo (`<dominio>.ngrok-free.dev`, en dashboard.ngrok.com › Domains). El authtoken se guarda solo en el equipo, nunca en el repositorio.

```
ngrok config add-authtoken <authtoken>
ngrok http 5690 --url https://<dominio>.ngrok-free.dev
```

La ventana debe quedar abierta y mostrar `Session Status online` y `Forwarding ... -> http://localhost:5690`. La misma petición del paso 12 funciona cambiando `http://localhost:5690` por `https://<dominio>.ngrok-free.dev`. Si se quiere que n8n muestre esa dirección en sus webhooks, se copia en `URL_PUBLICA` dentro de `.env` (terminada en `/`) y se aplica con `docker compose up -d`.

Dirección usada en la demostración: `https://aptly-surround-moneybags.ngrok-free.dev`. Prueba del 16-12-2026 a las 15:50: sin token respondió 403 y con token 200 en 6 segundos (ejecución 48). Demo del 18-12-2026, toda por esa dirección: F3 abrió el pendiente de F-806 (ejecución 191), la Jefatura aprobó con el botón del correo a las 13:21, F4 no duplicó el pendiente (192), dos preguntas en un mensaje se respondieron solas (193) y la falla provocada E4 hizo 3 intentos y pasó a Contingencia (194). Capturas D1 a D3 en `docs/capturas`. Fuera de las demostraciones, el túnel se mantiene apagado.

## 4. Uso

Un sistema de Adquisiciones, Postman o curl envía un POST en JSON al webhook, con la cabecera `X-Calbuco-Token`:

| Campo | Ejemplo | Para qué sirve |
|---|---|---|
| folio | F-806 | Identifica la factura |
| proveedor | P-102 | Con el folio, identifica el pendiente |
| monto | $500.001 | Se limpia y se compara con el umbral |
| mensaje | Aviso de factura F-806 de P-102 por $500.001. | Texto que lee el agente |
| canal | correo o interno_finanzas | Solo interno_finanzas respalda una decisión. En el laboratorio es un campo del mensaje, no una identidad comprobada (ver Limitaciones) |
| remitente | recepcion de documentos | Queda en el registro del caso |
| conversacion_id | conv-123 | Opcional. Mensajes con el mismo valor comparten memoria: una pregunta sin folio usa el de la conversación. Sin él, cada mensaje es una conversación nueva |

Si el formulario no trae folio ni proveedor, el agente los busca escritos en el mensaje («¿en qué va la F-802?»). Un mensaje sin el campo `monto` se trata como consulta o decisión, no como aviso: R1 se aplica cuando el campo viene vacío o con letras.

La respuesta trae `ejecucion_id`, `conversacion_id`, `origen_folio`, `aviso` (a quién se avisó), `derivado_a`, `regla`, `motivo`, `similitud_max`, `umbral_similitud`, `documentos_usados`, `pendiente_id` y `respuesta_agente`. Si hubo una falla, también sus datos. El mismo `ejecucion_id` aparece en la pestaña **Executions** de n8n y en las tablas `derivaciones` y `fallas`.

**Pruebas ampliadas (52 casos, automáticas).** `pruebas/suite` tiene el catálogo y el programa que envía cada mensaje, revisa la regla, el folio, el texto de la respuesta y el correo que llega a Mailpit, y aprieta los botones del correo en los casos de ciclo completo. Se corre dentro del contenedor de n8n (ya trae Node), con Gemini real, en unos 15 minutos:

```
docker compose cp pruebas\suite\correr_pruebas.js n8n:/tmp/correr_pruebas.js
docker compose cp pruebas\suite\catalogo_pruebas.json n8n:/tmp/catalogo_pruebas.json
docker compose exec -T -e CALBUCO_TOKEN=%TOKEN% -e MODO=real n8n node /tmp/correr_pruebas.js /tmp/catalogo_pruebas.json /tmp/resultados
docker compose cp n8n:/tmp/resultados resultados_pruebas
```

Conviene partir con las tablas limpias: borrar `derivaciones`, `fallas`, `pendientes` y `memoria_conversaciones` y volver a correr `schema.sql`. Además, cada corrida agrega su propia marca a los `conversacion_id` del catálogo (por ejemplo `conv-f01-202612182130`), para que una corrida no herede la memoria de otra. El CSV guarda la hora de envío de cada mensaje (`hora_envio_utc`). Con el simulador se usa `MODO=sim`: revisa reglas y correos, pero no el texto.

| Categoría (18-12-2026, corrida final, Gemini real) | Casos | Correcto | Derivó a una persona | Incorrecto |
|---|---|---|---|---|
| Reglas de negocio | 22 | 21 | 1 | 0 |
| Fallas de servicios | 3 | 3 | 0 | 0 |
| Base de conocimiento, preguntas con otras palabras | 13 | 12 | 0 | 1 |
| Fuera del tema (debe derivar) | 3 | 3 | 0 | 0 |
| Varias preguntas en un mensaje | 5 | 4 | 1 | 0 |
| Conversación de varios turnos | 6 | 3 | 3 | 0 |
| **Total** | **52** | **46 (88,5 %)** | **5 (9,6 %)** | **1 (1,9 %)** |

Los 5 casos que derivaron (7 mensajes) eran consultas de estado o de seguimiento con similitud entre 0,57 y 0,61: la respuesta del agente era correcta, pero quedó bajo el umbral y la regla R4 la mandó a revisión. Es el error del lado seguro. El programa también revisa el texto de esos mensajes, y en los 7 era correcto. El incorrecto es C07 («¿El pago al proveedor también lo ve este proceso?»): el agente respondió bien («El pago queda fuera del alcance del proceso»), pero el documento más parecido no fue el esperado, porque al corregir el texto de los recordatorios esa frase perdió peso en su documento (ejecución 299). A21 y A22 fueron a la analista con un texto que dice que la decisión no es válida, y F-806 siguió Pendiente. Cada mensaje tardó 7,7 segundos en promedio y 5,2 de mediana (ejecuciones 267 a 324, 18-12-2026 de 16:47 a 17:05); el más lento fue A02, con 89,4 segundos, por una demora de Gemini.

Corridas anteriores, también en `pruebas/resultados`: 17-12 y mañana del 18-12 (50 casos, 46 correctos, 4 derivados, 0 incorrectos) y tarde del 18-12 (`2026-12-18_resultados.csv` y `2026-12-18_resumen.txt`, 52 casos: 46 · 5 · 1). En esa corrida de la tarde, el texto de A21 decía que una decisión negada «es válida» y el programa no lo revisaba; lo encontró la tercera revisión externa y motivó la corrida final.

**Pruebas originales (16).** La carpeta `pruebas` tiene un archivo por prueba. Para enviarlas todas:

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

Al final de `schema.sql` vienen comentadas otras consultas de revisión (A a G: también avisos enviados y memoria).

**Mediciones.** `pruebas\medicion` tiene las 14 preguntas de calibración (C01 a C14) y los mensajes para comparar el prompt v1 con el v2 (P1 a P3). Se envían a `/webhook/calbuco-calibrar` y `/webhook/calbuco-comparar-prompts` con el mismo token.

**Apagar.** `docker compose stop` detiene los servicios sin borrar los datos; `docker compose up -d` los vuelve a encender.

## 5. Limitaciones

- **Antes de usar datos reales hay que autenticar a quien decide.** En el laboratorio, el canal `interno_finanzas` es un campo del JSON: quien tenga el token del webhook podría escribirlo. Y los botones del correo prueban que alguien abrió ese enlace, no quién fue: `decidido_por` guarda «Jefatura de Finanzas (botón del correo)», no el nombre de la persona, y un correo reenviado también sirve. Lo que sí está protegido: la decisión solo cambia un documento en estado Pendiente, una vez, y el agente no tiene ninguna herramienta que escriba. Para producción: inicio de sesión corporativo, un token distinto por sistema, permisos por rol y registro de la identidad de quien decide.
- El umbral de similitud (0,62) se calibró con solo 14 preguntas escritas por la autora: 8 pertinentes (0,66 a 0,81) y 6 ajenas (0,51 a 0,58). El margen es de unas 0,04; hay que recalibrarlo con casos reales.
- Gemini se usa en su nivel gratuito: tiene cuotas, a veces responde 503 por alta demanda y Google puede usar lo enviado para mejorar sus productos. Por eso solo se usan datos ficticios; con datos reales se necesitaría el nivel pagado.
- El texto del agente puede equivocarse (en F5 escribió «monto ilegible»; en E3 no mencionó la suspensión). Las decisiones las toman las reglas fijas, no el texto. En la corrida de la tarde del 18-12 el agente llegó a decir que una decisión negada «es válida» (A21), aunque el estado no cambió; desde entonces el flujo le entrega al agente el veredicto de las reglas y el catálogo revisa ese texto.
- Algunas respuestas son lentas: F5 tardó 154 segundos.
- Si la base de datos está detenida (E8), el Error Workflow no puede guardar la falla en la tabla: queda solo en las ejecuciones de n8n.
- Los correos van a Mailpit, un buzón de laboratorio. En producción se cambia la credencial SMTP por el servidor de correo de la empresa.
- El plazo del recordatorio es de 2 días corridos, no hábiles: hasta 3 recordatorios y, dos días después del tercero, escalamiento a la analista (hasta 8 días en total). La base de conocimiento decía «días hábiles» hasta el 18-12; se corrigió para que diga lo mismo que hace el flujo.
- La regla R4 mide la similitud con la base de conocimiento incluso en consultas de estado, que se responden con el registro: por eso algunas preguntas cortas de seguimiento van a revisión aunque la respuesta sea correcta.
- n8n no abre los botones del correo si los pide un programa (por ejemplo, un antivirus que revisa enlaces): solo cuenta el clic de una persona en el navegador.
- Depende de que el equipo y, para el acceso externo, el túnel estén encendidos.

## Seguridad

- Las claves viven solo en las credenciales de n8n. Los JSON de `workflows` llevan el nombre de cada credencial, nunca su valor.
- `credenciales/credenciales_ejemplo.json` trae solo los valores de prueba del laboratorio del curso, un token de ejemplo que hay que cambiar y la credencial «Gemini real» sin clave.
- `.env` y la carpeta `secretos` están en `.gitignore`.
- Las cinco imágenes de Docker están fijadas: n8n 2.44.6, postgres 17.6, Mailpit 1.34.1, y Python y pgvector por digest (la imagen exacta probada el 18-12-2026). Así otra persona instala lo mismo que se probó.

## Uso de inteligencia artificial

Se usó Claude (Anthropic) como asistente para ordenar ideas, redactar borradores, generar el código del laboratorio y revisar los textos. Las decisiones de diseño, la ejecución de las pruebas y la verificación de cada resultado son de la autora. Gemini (Google) es un componente del sistema, no una ayuda de redacción.

Además, se usó Gemini (Google) en su aplicación web, modo «Análisis más profundo» (4 Neon), para evaluar el proyecto con una rúbrica estricta antes de la entrega, en dos rondas. Sus observaciones (tabla del backlog, retrospectiva, pruebas con revisión del texto, riesgo de los botones del correo, entre otras) fueron revisadas por la autora y las que correspondían se aplicaron.

Por último, se pidió una tercera revisión independiente a ChatGPT (OpenAI), con la misma rúbrica estricta y el paquete del repositorio. Encontró dos errores reales que las revisiones anteriores no vieron: el texto del caso A21 y la diferencia entre días hábiles y corridos en la base de conocimiento. Ambos se corrigieron y las 52 pruebas se volvieron a correr.
