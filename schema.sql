-- Evelyn Álvarez · Proyecto final · Caso B de Calbuco (seguimiento de aprobaciones de Finanzas)
-- Crea o actualiza las tablas del flujo. Datos ficticios, montos en CLP.
-- Se puede ejecutar más de una vez: no borra datos ni duplica filas.

CREATE EXTENSION IF NOT EXISTS vector;

-- 1) Registro de pendientes: una fila por factura que espera la decisión de Finanzas
CREATE TABLE IF NOT EXISTS pendientes (
  id              SERIAL PRIMARY KEY,
  folio           TEXT NOT NULL,
  proveedor       TEXT NOT NULL,
  monto_total     NUMERIC(14,0),
  estado          TEXT NOT NULL DEFAULT 'Pendiente',
  fecha_aviso     TIMESTAMPTZ NOT NULL DEFAULT now(),
  fecha_respuesta TIMESTAMPTZ,
  decidido_por    TEXT,
  evidencia       TEXT,
  recordatorios   INT NOT NULL DEFAULT 0,
  CONSTRAINT pendiente_unico UNIQUE (folio, proveedor)   -- control de duplicados
);

INSERT INTO pendientes (folio, proveedor, monto_total, estado, fecha_aviso, fecha_respuesta, decidido_por, evidencia) VALUES
  ('F-802', 'P-102', 500001, 'Pendiente',             now() - interval '3 days', NULL, NULL, NULL),
  ('F-805', 'P-101', 780000, 'Aprobado por Finanzas', now() - interval '5 days', now() - interval '2 days',
   'Jefatura de Finanzas', 'Canal interno: decisión registrada con folio, proveedor, nombre y fecha')
ON CONFLICT (folio, proveedor) DO NOTHING;

-- 2) Base de conocimiento: 4 documentos del caso B con su vector de 768 valores
CREATE TABLE IF NOT EXISTS conocimiento_caso_b (
  id        SERIAL PRIMARY KEY,
  titulo    TEXT UNIQUE NOT NULL,
  contenido TEXT NOT NULL,
  embedding vector(768) NOT NULL
);
-- Las filas las carga el workflow "Calbuco B · Cargar base de conocimiento".

-- 3) Derivaciones: qué decidió el flujo con cada mensaje y por qué
CREATE TABLE IF NOT EXISTS derivaciones (
  id               SERIAL PRIMARY KEY,
  creado           TIMESTAMPTZ NOT NULL DEFAULT now(),
  folio            TEXT,
  proveedor        TEXT,
  derivado_a       TEXT NOT NULL,
  regla            TEXT NOT NULL,
  motivo           TEXT NOT NULL,
  similitud_max    NUMERIC(6,4),
  respuesta_agente TEXT
);
ALTER TABLE derivaciones ADD COLUMN IF NOT EXISTS ejecucion_id TEXT;
ALTER TABLE derivaciones ADD COLUMN IF NOT EXISTS pendiente_id INT;
DO $$ BEGIN
  ALTER TABLE derivaciones ADD CONSTRAINT derivaciones_pendiente_fk
    FOREIGN KEY (pendiente_id) REFERENCES pendientes(id) ON DELETE SET NULL;
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

-- 4) Fallas: cada error de un servicio, con lo necesario para retomar el caso (nunca claves)
CREATE TABLE IF NOT EXISTS fallas (
  id            SERIAL PRIMARY KEY,
  creado        TIMESTAMPTZ NOT NULL DEFAULT now(),
  ejecucion_id  TEXT,
  folio         TEXT,
  proveedor     TEXT,
  nodo          TEXT NOT NULL,
  codigo        TEXT,
  intentos      INT NOT NULL DEFAULT 1,
  categoria     TEXT NOT NULL,          -- transitoria, configuracion o inesperada
  accion        TEXT NOT NULL,
  detalle       TEXT,
  pendiente_id  INT REFERENCES pendientes(id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS derivaciones_ejecucion_idx ON derivaciones (ejecucion_id);
CREATE INDEX IF NOT EXISTS fallas_ejecucion_idx ON fallas (ejecucion_id);

-- ===== Consultas de revisión =====
-- A) Vectores guardados:   SELECT id, titulo, vector_dims(embedding) AS dimensiones FROM conocimiento_caso_b ORDER BY id;
-- B) Pendientes:           SELECT folio, proveedor, monto_total, estado, decidido_por FROM pendientes ORDER BY id;
-- C) Pendientes sin respuesta hace más de 2 días (para el recordatorio, aún no automatizado):
--    SELECT folio, proveedor, fecha_aviso FROM pendientes WHERE estado = 'Pendiente' AND fecha_aviso < now() - interval '2 days';
-- D) Últimas derivaciones: SELECT ejecucion_id, folio, derivado_a, regla, similitud_max FROM derivaciones ORDER BY id DESC LIMIT 10;
-- E) Últimas fallas:       SELECT ejecucion_id, folio, nodo, codigo, intentos, categoria, accion FROM fallas ORDER BY id DESC LIMIT 10;
