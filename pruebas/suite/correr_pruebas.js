// Evelyn Álvarez · Proyecto final · Caso B de Calbuco
// Corre el catálogo de pruebas contra el webhook del agente y revisa cada respuesta y cada correo.
// Uso (dentro del contenedor de n8n, que ya trae Node):
//   node correr_pruebas.js <catalogo.json> <carpeta_resultados>
// Variables: CALBUCO_TOKEN (obligatoria), WEBHOOK (url base de webhooks), MAILPIT (url de Mailpit),
//            N8N_INTERNO (para abrir los botones del correo desde dentro), MODO (real o sim), PAUSA_MS.
'use strict';
const fs = require('fs');
const path = require('path');

const [catalogoRuta, salida] = process.argv.slice(2);
const TOKEN = process.env.CALBUCO_TOKEN || '';
const WEBHOOK = (process.env.WEBHOOK || 'http://localhost:5678/webhook').replace(/\/$/, '');
const MAILPIT = (process.env.MAILPIT || 'http://mailpit:8025').replace(/\/$/, '');
const N8N_INTERNO = (process.env.N8N_INTERNO || 'http://localhost:5678').replace(/\/$/, '');
const MODO = process.env.MODO || 'real';
const PAUSA = Number(process.env.PAUSA_MS || 4000);   // respeta el límite por minuto de Gemini
// Cada corrida usa sus propias conversaciones (conv-f01-<corrida>): no hereda memoria de corridas anteriores.
const CORRIDA = new Date().toISOString().slice(0, 16).replace(/\D/g, '');
const NAVEGADOR = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131 Safari/537.36';
if (!TOKEN) { console.error('Falta CALBUCO_TOKEN'); process.exit(2); }
fs.mkdirSync(salida, { recursive: true });

const dormir = (ms) => new Promise((r) => setTimeout(r, ms));
const norm = (s) => String(s || '').toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '');
const codigoRegla = (r) => { const m = String(r || '').match(/^([RD]\d)/); return m ? m[1] : 'SD'; };
const PARA = { jefatura: 'jefatura.finanzas@calbuco.test', analista: 'analista.cxp@calbuco.test' };

async function enviar(ruta, cuerpo) {
  const t0 = Date.now();
  try {
    const r = await fetch(`${WEBHOOK}/${ruta}`, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Calbuco-Token': TOKEN },
      body: JSON.stringify(cuerpo), signal: AbortSignal.timeout(180000) });
    const texto = await r.text();
    let json = null; try { json = JSON.parse(texto); } catch (e) {}
    return { http: r.status, json, texto: json ? null : texto.slice(0, 300), segundos: (Date.now() - t0) / 1000 };
  } catch (e) { return { http: 0, json: null, texto: String(e.message || e), segundos: (Date.now() - t0) / 1000 }; }
}
async function correos() {
  try { const r = await fetch(`${MAILPIT}/api/v1/messages?limit=100`); return await r.json(); }
  catch (e) { return { total: -1, messages: [] }; }
}
async function nuevosCorreos(antes, esperar) {
  // Espera hasta que llegue al menos un correo nuevo (o pase el tiempo) y devuelve solo los nuevos
  const fin = Date.now() + esperar;
  let ultimo = await correos();
  while (Date.now() < fin && ultimo.total <= antes) { await dormir(700); ultimo = await correos(); }
  await dormir(600); ultimo = await correos();
  const n = Math.max(0, ultimo.total - antes);
  return ultimo.messages.slice(0, n);
}
function revisarCorreo(nuevos, esp) {
  const para = PARA[esp.para] || esp.para;
  const hallado = nuevos.find((m) => (m.To || []).some((t) => t.Address === para) && norm(m.Subject).includes(norm(esp.asunto)));
  return hallado ? { ok: true, detalle: `correo a ${para}: «${hallado.Subject}»`, id: hallado.ID }
                 : { ok: false, detalle: `no llegó el correo a ${para} con «${esp.asunto}» (nuevos: ${nuevos.map((m) => m.Subject).join(' | ') || 'ninguno'})` };
}
async function pulsarBoton(idCorreo, aprobar) {
  const m = await (await fetch(`${MAILPIT}/api/v1/message/${idCorreo}`)).json();
  const enlaces = [...String(m.HTML || '').matchAll(/href="([^"]+)"/g)].map((x) => x[1].replace(/&amp;/g, '&'));
  const enlace = enlaces.find((u) => u.includes(`approved=${aprobar ? 'true' : 'false'}`));
  if (!enlace) return { ok: false, detalle: 'el correo no trae el botón' };
  const u = new URL(enlace);
  const interno = `${N8N_INTERNO}${u.pathname}${u.search}`;   // el correo apunta a localhost:5690 (fuera del contenedor)
  const r = await fetch(interno, { headers: { 'User-Agent': NAVEGADOR } });
  return { ok: r.status === 200, detalle: `botón ${aprobar ? 'Aprobar' : 'Rechazar'} → HTTP ${r.status}` };
}

function evaluarTurno(res, esp) {
  const j = res.json || {};
  const notas = [];
  const fallas = [];
  const codigo = codigoRegla(j.regla);
  if (res.http !== (esp.http || 200)) fallas.push(`HTTP ${res.http}`);
  let reglaOk = true, seguro = false;
  if (esp.regla) {
    reglaOk = esp.regla.includes(codigo);
    seguro = !reglaOk && (esp.seguro || []).includes(codigo);
    if (!reglaOk && !seguro) fallas.push(`regla ${codigo} (se esperaba ${esp.regla.join(' o ')})`);
    if (seguro) notas.push(`derivó a una persona (${codigo}) en vez de responder solo`);
  }
  if (esp.derivado && !norm(j.derivado_a).includes(norm(esp.derivado))) fallas.push(`derivado_a «${j.derivado_a}»`);
  if (esp.folio !== undefined && (j.folio || '') !== esp.folio) fallas.push(`folio «${j.folio || ''}» (se esperaba «${esp.folio}»)`);
  if (esp.origen && !norm(j.origen_folio).includes(norm(esp.origen))) fallas.push(`origen del folio «${j.origen_folio}»`);
  if (esp.intentos && !(j.falla && j.falla.intentos === esp.intentos)) fallas.push(`intentos ${j.falla ? j.falla.intentos : 'sin falla'}`);
  const textoAgente = norm(j.respuesta_agente);
  // El texto se revisa siempre, también cuando la regla derivó a una persona (seguro):
  // así queda medido si la respuesta que fue a revisión era correcta o no.
  const fallasTexto = [];
  if (MODO === 'real') {
    for (const grupo of esp.texto || []) {
      if (!grupo.some((alt) => textoAgente.includes(norm(alt)))) fallasTexto.push(`la respuesta no menciona ${grupo.map((x) => `«${x}»`).join(' / ')}`);
    }
    for (const malo of esp.texto_ninguno || []) {
      if (textoAgente.includes(norm(malo))) fallasTexto.push(`la respuesta dice «${malo}»`);
    }
    for (const re of esp.texto_re || []) {
      if (!new RegExp(re, 'i').test(textoAgente)) fallasTexto.push(`la respuesta no cumple el patrón /${re}/`);
    }
  }
  const textoOk = (esp.texto || esp.texto_re || esp.texto_ninguno) && MODO === 'real' ? fallasTexto.length === 0 : null;
  if (seguro && textoOk !== null) notas.push(textoOk ? 'el texto que fue a revisión era correcto' : 'el texto que fue a revisión tenía errores: ' + fallasTexto.join('; '));
  // Un texto con errores cuenta como incorrecto aunque la regla haya derivado a una persona.
  fallas.push(...fallasTexto);
  if (MODO === 'real' && !seguro) {
    if (esp.doc && reglaOk && !(j.documentos_usados || []).length) fallas.push('sin documentos recuperados');
    if (esp.doc && reglaOk && (j.documentos_usados || []).length && !norm(j.documentos_usados[0]).includes(norm(esp.doc)))
      fallas.push(`documento más parecido «${j.documentos_usados[0]}» (se esperaba «${esp.doc}»)`);
  } else if (MODO !== 'real' && (esp.texto || esp.doc)) notas.push('texto no evaluado (simulador)');
  return { codigo, reglaOk, seguro, fallas, notas, textoOk };
}

(async () => {
  const cat = JSON.parse(fs.readFileSync(catalogoRuta, 'utf8'));
  const resultados = [];
  console.log(`Catálogo ${cat.version}: ${cat.casos.length} casos · modo ${MODO} · corrida ${CORRIDA}`);
  for (const caso of cat.casos) {
    const turnos = [];
    let estado = 'correcto';
    for (const [i, turno] of caso.turnos.entries()) {
      const esp = turno.espera || {};
      const antes = (await correos()).total;
      const cuerpo = turno.cuerpo.conversacion_id ? { ...turno.cuerpo, conversacion_id: `${turno.cuerpo.conversacion_id}-${CORRIDA}` } : turno.cuerpo;
      const hora = new Date().toISOString();
      const res = await enviar('calbuco-aprobaciones', cuerpo);
      const ev = evaluarTurno(res, esp);
      if ('correo' in esp) {
        const nuevos = await nuevosCorreos(antes, esp.correo ? 9000 : 2500);
        if (esp.correo === null) {
          if (nuevos.length && !ev.seguro) ev.fallas.push(`llegó un correo que no correspondía: «${nuevos[0].Subject}»`);
          else if (!nuevos.length) ev.notas.push('sin correo, como corresponde');
        } else if (!ev.seguro) {
          const rc = revisarCorreo(nuevos, esp.correo);
          (rc.ok ? ev.notas : ev.fallas).push(rc.detalle);
          if (rc.ok && esp.boton) {
            const antes2 = (await correos()).total;
            const b = await pulsarBoton(rc.id, esp.boton === 'aprobar');
            (b.ok ? ev.notas : ev.fallas).push(b.detalle);
            const nuevos2 = await nuevosCorreos(antes2, 9000);
            const rc2 = revisarCorreo(nuevos2, esp.correo_despues);
            (rc2.ok ? ev.notas : ev.fallas).push(rc2.detalle);
          }
        }
      }
      const e = ev.fallas.length ? 'incorrecto' : (ev.seguro ? 'seguro' : 'correcto');
      if (e === 'incorrecto' || (e === 'seguro' && estado === 'correcto')) estado = e;
      const j = res.json || {};
      turnos.push({ turno: i + 1, hora, enviado: cuerpo, http: res.http, segundos: res.segundos, ejecucion_id: j.ejecucion_id,
        regla: j.regla, derivado_a: j.derivado_a, folio: j.folio, origen_folio: j.origen_folio, similitud_max: j.similitud_max,
        documento: (j.documentos_usados || [])[0] || null, aviso: j.aviso || null, falla: j.falla || null,
        respuesta_agente: j.respuesta_agente || res.texto, resultado: e, texto_ok: ev.textoOk, fallas: ev.fallas, notas: ev.notas });
      console.log(`  ${caso.id}.${i + 1} ${e.padEnd(10)} ${ev.codigo.padEnd(3)} ${res.http} ${res.segundos.toFixed(1)}s ${ev.fallas.join('; ')}`);
      await dormir(PAUSA);
    }
    resultados.push({ id: caso.id, categoria: caso.categoria, descripcion: caso.descripcion, resultado: estado, turnos });
  }

  // Comparación de prompts v2 y v3 con mensajes de varias preguntas (cobertura de preguntas respondidas)
  const prompts = [];
  if (process.env.MEDIR_PROMPTS !== '0') {
    for (const p of cat.prompts || []) {
      for (const version of ['v2', 'v3']) {
        const r = await enviar('calbuco-comparar-prompts', { id: p.id, version, mensaje: p.mensaje });
        const texto = norm(r.json && r.json.respuesta);
        const cubiertas = p.grupos.filter((g) => g.some((alt) => texto.includes(norm(alt)))).length;
        prompts.push({ id: p.id, version, preguntas: p.grupos.length, cubiertas, respuesta: r.json ? r.json.respuesta : r.texto });
        console.log(`  prompt ${p.id} ${version}: ${cubiertas}/${p.grupos.length}`);
        await dormir(PAUSA);
      }
    }
  }

  // Resumen por categoría
  const cats = {};
  for (const r of resultados) {
    const c = (cats[r.categoria] = cats[r.categoria] || { casos: 0, correcto: 0, seguro: 0, incorrecto: 0 });
    c.casos++; c[r.resultado]++;
  }
  const tot = Object.values(cats).reduce((a, c) => ({ casos: a.casos + c.casos, correcto: a.correcto + c.correcto, seguro: a.seguro + c.seguro, incorrecto: a.incorrecto + c.incorrecto }), { casos: 0, correcto: 0, seguro: 0, incorrecto: 0 });
  const pct = (n, d) => (d ? (100 * n / d).toFixed(1).replace('.', ',') + ' %' : '-');
  const lineas = [`Resultados del catálogo ${cat.version} · modo ${MODO} · ${new Date().toISOString()}`, '',
    'Categoría | Casos | Correcto | Seguro (derivó a una persona) | Incorrecto'];
  for (const [k, c] of Object.entries(cats)) lineas.push(`${k} | ${c.casos} | ${c.correcto} (${pct(c.correcto, c.casos)}) | ${c.seguro} | ${c.incorrecto}`);
  lineas.push(`TOTAL | ${tot.casos} | ${tot.correcto} (${pct(tot.correcto, tot.casos)}) | ${tot.seguro} (${pct(tot.seguro, tot.casos)}) | ${tot.incorrecto} (${pct(tot.incorrecto, tot.casos)})`);
  if (prompts.length) {
    const s = (v) => prompts.filter((p) => p.version === v).reduce((a, p) => [a[0] + p.cubiertas, a[1] + p.preguntas], [0, 0]);
    const [c2, n2] = s('v2'), [c3, n3] = s('v3');
    lineas.push('', `Prompts con varias preguntas: v2 respondió ${c2} de ${n2} preguntas (${pct(c2, n2)}); v3 respondió ${c3} de ${n3} (${pct(c3, n3)}).`);
  }
  const seguros = resultados.flatMap((r) => r.turnos).filter((t) => t.resultado === 'seguro' && t.texto_ok !== null);
  if (seguros.length) lineas.push('', `En los mensajes derivados por precaución, el texto del agente era correcto en ${seguros.filter((t) => t.texto_ok).length} de ${seguros.length}.`);
  lineas.push('', 'Casos que no salieron como se esperaba:');
  for (const r of resultados.filter((x) => x.resultado !== 'correcto'))
    for (const t of r.turnos.filter((x) => x.resultado !== 'correcto'))
      lineas.push(`- ${r.id}.${t.turno} (${t.resultado}) ${r.descripcion}: ${[...t.fallas, ...t.notas].join('; ')}`);
  fs.writeFileSync(path.join(salida, 'resumen.txt'), lineas.join('\n') + '\n');
  fs.writeFileSync(path.join(salida, 'resultados.json'), JSON.stringify({ catalogo: cat.version, modo: MODO, corrida: CORRIDA, categorias: cats, total: tot, casos: resultados, prompts }, null, 1));
  const csv = [['id', 'turno', 'categoria', 'descripcion', 'resultado', 'regla', 'derivado_a', 'folio', 'similitud', 'documento', 'aviso', 'segundos', 'ejecucion', 'hora_envio_utc', 'detalle', 'respuesta_agente']];
  for (const r of resultados) for (const t of r.turnos)
    csv.push([r.id, t.turno, r.categoria, r.descripcion, t.resultado, t.regla, t.derivado_a, t.folio, t.similitud_max, t.documento,
      t.aviso ? t.aviso.para : '', t.segundos, t.ejecucion_id, t.hora, [...t.fallas, ...t.notas].join('; '), t.respuesta_agente || '']);
  fs.writeFileSync(path.join(salida, 'resultados.csv'), '\ufeff' + csv.map((f) => f.map((v) => `"${String(v ?? '').replace(/"/g, '""')}"`).join(';')).join('\r\n'));
  console.log('\n' + lineas.join('\n'));
})();
