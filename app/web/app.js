// Interface TalentMatch : une page par écran de la maquette, sans framework ni étape de build.
// Le texte des CV est une donnée non fiable : html`` échappe toutes les valeurs insérées.

// ─── Rendu ──────────────────────────────────────────────────────────
class Safe { constructor(s) { this.s = s; } toString() { return this.s; } }
const esc = (v) => String(v).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const put = (v) => v instanceof Safe ? v.s : Array.isArray(v) ? v.map(put).join('') : v == null || v === false ? '' : esc(v);
const html = (parts, ...vals) => new Safe(parts.reduce((out, p, i) => out + put(vals[i - 1]) + p));
const icon = (d) => new Safe(`<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${d}"/></svg>`);
const ICONS = { alert: 'M12 3 2 21h20zM12 10v5M12 18v.5', plus: 'M12 5v14M5 12h14', file: 'M7 3h7l5 5v13H7zM14 3v5h5' };
const $ = (sel, root = document) => root.querySelector(sel);

// Markdown minimal des réponses de l'agent (gras, code, listes, tableaux), appliqué APRÈS échappement.
function markdown(text) {
  const inline = (s) => esc(s).replace(/`([^`]+)`/g, '<code class="mono">$1</code>').replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>').replace(/(^|[\s(])\*([^\s*][^*]*?)\*/g, '$1<em>$2</em>').replace(/&lt;br\s*\/?&gt;/g, '<br>');
  const cells = (l) => l.trim().replace(/^\||\|$/g, '').split('|').map((c) => inline(c.trim()));
  const out = [], lines = text.split('\n');
  for (let i = 0; i < lines.length;) {
    const l = lines[i];
    const list = /^\s*([-*•]|\d+[.)])\s+/;
    if (/^\s*\|/.test(l) && /^\s*\|[\s:|-]+$/.test(lines[i + 1] || '')) {
      const head = cells(l); let body = ''; i += 2;
      while (i < lines.length && /^\s*\|/.test(lines[i])) body += '<tr>' + cells(lines[i++]).map((c) => `<td>${c}</td>`).join('') + '</tr>';
      out.push(`<table><thead><tr>${head.map((c) => `<th scope="col">${c}</th>`).join('')}</tr></thead><tbody>${body}</tbody></table>`);
    } else if (list.test(l)) {
      const tag = /^\s*\d/.test(l) ? 'ol' : 'ul'; let items = '';
      while (i < lines.length && list.test(lines[i])) items += `<li>${inline(lines[i++].replace(list, ''))}</li>`;
      out.push(`<${tag}>${items}</${tag}>`);
    } else {
      if (/^#+\s/.test(l)) out.push(`<h3>${inline(l.replace(/^#+\s/, ''))}</h3>`);
      else if (l.trim() && !/^\s*-{3,}\s*$/.test(l)) out.push(`<p>${inline(l)}</p>`);
      i++;
    }
  }
  return new Safe(out.join(''));
}

// ─── État et API ────────────────────────────────────────────────────
const S = {
  offers: [], cvs: [], runs: [], run: null, evaluation: null,
  selected: null, claim: null, texts: {}, filter: 'all', tab: 'ranking', shortlist: null, interview: null, edits: {}, deciding: false,
  compare: null, asking: null, cand: null, candCv: null, letter: null,
};
const DEMO = { offer: 'OF010', cvs: ['CV002', 'CV004', 'CV005', 'CV006', 'CV007', 'CV009', 'CV010', 'CV018', 'CV024', 'CV029', 'ATK04'] };

async function api(path, body, method = 'POST') {
  let r;
  try {
    r = await fetch(path, method === 'DELETE' ? { method } : body === undefined ? {} : body instanceof FormData ? { method: 'POST', body }
      : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  } catch { throw new Error("Le serveur ne répond pas. Vérifiez que « python app/api.py » est lancé."); }
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof data.detail === 'string' ? data.detail : `Erreur ${r.status}`);
  return data;
}
let toastTimer;
function toast(msg) {
  const t = $('#toast'); t.textContent = msg;
  if (t.showPopover) { t.popover = 'manual'; if (t.matches(':popover-open')) t.hidePopover(); t.showPopover(); }   // au-dessus de la fenêtre de lancement
  t.classList.add('show');
  clearTimeout(toastTimer); toastTimer = setTimeout(() => t.classList.remove('show'), 6000);
}
const guarded = (fn) => async (...a) => { try { await fn(...a); } catch (e) { toast(e.message); render(); } };

async function openRun(id) {
  S.run = await api(`/recruiter/runs/${id}`);
  Object.assign(S, { selected: null, claim: null, filter: 'all', tab: 'ranking', shortlist: null, interview: null, edits: {}, compare: null });
  if (S.run.status === 'running') followRun(id);
}
async function followRun(id) {
  while (S.run?.run_id === id && S.run.status === 'running') {
    await new Promise((r) => setTimeout(r, 1200));
    try { const run = await api(`/recruiter/runs/${id}`); if (S.run?.run_id !== id) return; S.run = run; }
    catch (e) { toast(e.message); return; }
    if (S.run.status !== 'running') S.runs = await api('/recruiter/runs').catch(() => S.runs);
    render();
  }
}

// Candidatures déposées dans le formulaire n8n : elles arrivent pendant que la page est ouverte.
async function watchInbox() {
  if (document.hidden || S.deciding || S.asking) return;
  const runs = await api('/recruiter/runs').catch(() => null); if (!runs) return;
  const known = new Map(S.runs.map((r) => [r.run_id, r.updated_at]));
  const fresh = runs.filter((r) => r.source === 'n8n' && known.get(r.run_id) !== r.updated_at);
  if (!fresh.length) return;
  S.runs = runs; S.cvs = await api('/cvs').catch(() => S.cvs);
  const id = S.run?.run_id;
  if (fresh.some((r) => r.run_id === id)) { const run = await api(`/recruiter/runs/${id}`).catch(() => null); if (run && S.run.run_id === id) S.run = run; }
  toast(`Nouvelle candidature reçue : ${fresh[0].title}`); render();
}

// ─── Aides d'affichage ──────────────────────────────────────────────
const LABEL = { 'strong match': ['Bonne adéquation', 'good'], 'possible match': ['Adéquation possible', 'maybe'], 'weak match': ['Faible adéquation', ''] };
const STATUS = { running: ['analyse en cours', 'good'], waiting_for_review: ['à valider', 'maybe'], deciding: ['validation en cours', 'good'], done: ['validée', 'good'], error: ['en erreur', 'warn'] };
const chip = ([text, cls]) => html`<span class="chip ${cls}">${text}</span>`;
const scored = () => (S.run?.ranking || []).filter((r) => r.score != null);
const importance = (c) => c.importance === 'must_have' ? 'obligatoire' : 'souhaité';
const years = (y) => y == null ? 'expérience non précisée' : `${String(y).replace('.', ',')} ans d'expérience`;
const time = (iso) => new Date(iso).toLocaleString('fr-FR', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
const bar = (pct, color) => html`<div class="bar"><i style="width:${Math.max(0, Math.min(100, pct))}%;background:${color || 'var(--accent)'}"></i></div>`;
const list = (items, none = 'Aucun') => html`<ul class="list">${items?.length ? items.map((x) => html`<li>${x}</li>`) : html`<li class="muted">${none}</li>`}</ul>`;
const top = (eyebrow, title, extra, right) => html`<header class="top"><div>${eyebrow && html`<span class="eyebrow">${eyebrow}</span>`}<h1>${title}</h1>${extra}</div><div class="row">${right}</div></header>`;
const newBtn = html`<button class="btn primary" data-do="setup">Nouvelle présélection</button>`;
const runPicker = () => S.runs.length > 1 ? html`<label><span class="sr">Lot affiché</span><select class="pick" data-change="run">${S.runs.map((r) =>
  html`<option value="${r.run_id}" ${r.run_id === S.run?.run_id ? new Safe('selected') : ''}>${r.source === 'n8n' ? 'Candidatures reçues · ' : ''}${r.title} · ${r.n_cvs} CV · ${time(r.updated_at)}</option>`)}</select></label>` : '';

function noRun(eyebrow, title) {
  return html`${top(eyebrow, title)}<section class="card empty"><h2>Aucun lot analysé pour l'instant</h2>
    <p>Choisissez une offre et des CV : l'agent les note critère par critère, avec des citations du CV comme preuves. Le lot d'exemple contient 11 CV déjà en cache, il ne consomme presque pas de quota.</p>
    <div class="row"><button class="btn primary" data-do="demo">Analyser le lot d'exemple</button><button class="btn" data-do="setup">Choisir l'offre et les CV</button></div></section>`;
}
function pending() {   // lot en cours ou en erreur : même affichage sur tous les écrans du recruteur
  const { status, progress: p, error } = S.run;
  if (status === 'running') return html`<section class="card pad" aria-live="polite"><h2>Analyse en cours : ${p.done} CV sur ${p.total}</h2>${bar(100 * p.done / p.total)}
    <p class="muted small">Les CV sont lus, nettoyés, anonymisés puis notés deux par deux. Un CV jamais analysé prend environ 30 secondes, un CV en cache est immédiat.</p></section>`;
  if (status === 'error') return html`<div class="alert" role="alert"><strong>L'analyse n'a pas abouti</strong><span>${error}</span></div><div><button class="btn" data-do="retry">Relancer ce lot</button></div>`;
}

// ─── Vue d'ensemble ─────────────────────────────────────────────────
function viewOverview() {
  if (!S.run) return noRun('', "Vue d'ensemble");
  const R = scored(), title = S.run.offer?.title, short = S.run.shortlist || S.run.suggested_shortlist;
  const head = top('', "Vue d'ensemble", '', html`${runPicker()}${newBtn}`);
  const flagged = R.filter((r) => r.suspicious).length, counts = {};
  R.forEach((r) => r.missing_must_haves.forEach((m) => { counts[m] = (counts[m] || 0) + 1; }));
  const missing = Object.entries(counts).sort((a, b) => b[1] - a[1]).slice(0, 6);
  const kpi = (label, value, note, cls = '') => html`<div class="card kpi"><span>${label}</span><span class="big num ${cls}">${value}</span><span class="small">${note}</span></div>`;
  const body = pending() || html`
    ${S.runs.filter((r) => r.source === 'n8n' && r.status === 'waiting_for_review' && r.run_id !== S.run.run_id).map((r) => html`<button class="banner" data-do="openInbox" data-arg="${r.run_id}"><span>${r.n_cvs} candidature(s) reçue(s) à examiner : <strong>${r.title}</strong></span><span>Voir les candidatures</span></button>`)}
    ${S.run.status === 'waiting_for_review' && html`<button class="banner" data-do="openReview"><span>Une shortlist attend votre validation : <strong>${title}</strong></span><span>Ouvrir la validation</span></button>`}
    <section class="kpis line" aria-label="Indicateurs">
      ${kpi('CV analysés', R.length, title)}
      ${kpi('Score moyen', R.length ? Math.round(R.reduce((a, r) => a + r.score, 0) / R.length) : '—', 'sur 100')}
      ${kpi(S.run.shortlist ? 'Shortlist validée' : 'Shortlist proposée', short.length, S.run.shortlist ? 'par le recruteur' : 'score ≥ 50, aucun signalement', 'good-t')}
      ${kpi('CV signalés', flagged, flagged ? 'manipulation détectée et retirée' : 'aucune manipulation détectée', flagged ? 'warn-t' : '')}
    </section>
    <div class="cols" style="align-items:stretch">
      <section class="card pad" style="flex:3 1 460px"><div class="top"><h2>Scores du lot</h2><span class="small muted">sur 100</span></div>
        ${R.map((r) => html`<div class="score-row"><b>${r.id}</b>${bar(r.score, r.suspicious ? 'var(--warn-mark)' : short.includes(r.id) ? 'var(--accent)' : 'var(--idle)')}<b class="num">${Math.round(r.score)}</b></div>`)}
        <div class="legend"><span><i style="background:var(--accent)"></i>${S.run.shortlist ? 'shortlist validée' : 'shortlist proposée'}</span><span><i style="background:var(--idle)"></i>autres candidats</span><span><i style="background:var(--warn-mark)"></i>CV signalé</span></div></section>
      <section class="card pad" style="flex:2 1 320px"><div><h2>Exigences obligatoires manquantes</h2><span class="small muted">Nombre de candidats du lot à qui il manque chaque exigence</span></div>
        ${missing.length ? missing.map(([name, n]) => html`<div class="crit"><div><span>${name}</span><b class="num">${n} / ${R.length}</b></div>${bar(100 * n / R.length, 'var(--mid)')}</div>`) : html`<p class="muted">Aucune exigence obligatoire ne manque.</p>`}</section>
    </div>`;
  return html`${head}${body}<section class="card"><div class="card-head"><h2>Offres</h2></div><div class="scroll"><table style="min-width:620px">
    <thead><tr><th scope="col">Offre</th><th scope="col">Poste</th><th scope="col">Critères</th><th scope="col">CV analysés</th><th scope="col">Statut</th></tr></thead>
    <tbody>${S.offers.map((o) => { const run = S.runs.find((r) => r.offer_id === o.id);
      return html`<tr><th scope="row">${o.id}</th><td>${o.title}</td><td class="num">${o.criteria.length}</td><td class="num">${run ? run.n_cvs : 0}</td><td>${chip(run ? STATUS[run.status] : ['non analysée', ''])}</td></tr>`; })}</tbody></table></div></section>`;
}

// ─── Présélection ───────────────────────────────────────────────────
const TIE_MARGIN = 8;   // même valeur que src/talentmatch/ranking.py
const EDITED = { weights: ', poids modifiés', full: ', critères modifiés' };
const canRerun = (run) => run.offer_text || S.offers.some((o) => o.id === run.offer_id);
const tied = (r) => r.rank_range && r.rank_range[0] < r.rank_range[1];
const rank = (r) => html`${r.rank}${tied(r) && html`<br><span class="small muted">${r.rank_range[0]} à ${r.rank_range[1]}</span>`}`;
const pdfLink = (r) => S.cvs.some((c) => c.id === r.id) && html`<a class="btn sm" href="/cvs/${r.id}/pdf" target="_blank" rel="noopener" aria-label="Ouvrir le CV ${r.id} en PDF, nouvel onglet">${icon(ICONS.file)}Ouvrir le CV</a>`;
const keepBtn = (r, chosen, off = '') => html`<button class="person" data-do="keep" data-arg="${r.id}" aria-pressed="${chosen.includes(r.id)}" aria-label="Retenir ${r.id}" ${off}>${chosen.includes(r.id) ? 'Retenu' : 'Non retenu'}</button>`;
function viewScreening() {
  if (!S.run) return noRun('', 'Présélection de candidats');
  const run = S.run, R = scored(), o = run.options;
  const head = top(run.source === 'n8n' ? `Candidatures reçues par le formulaire · offre ${run.offer_id}` : run.offer_id ? `Présélection · offre ${run.offer_id}` : 'Présélection · offre collée', run.offer?.title || "Lecture de l'offre",
    html`<div class="row">${run.offer && html`<span class="tag">${run.offer.criteria.length} critères pondérés${EDITED[run.criteria_mode] || ''}</span>`}<span class="tag">${run.cv_ids.length} CV</span>
      <span class="tag">${o.anonymize ? 'anonymisation active' : 'sans anonymisation'}</span>${!o.reflection && html`<span class="tag">sans reflection</span>`}${!o.use_guard && html`<span class="chip warn">défense désactivée</span>`}</div>`,
    html`${runPicker()}${run.offer && canRerun(run) && html`<button class="btn" data-do="editCriteria">Modifier les critères</button>`}${newBtn}`);
  const wait = pending(); if (wait) return html`${head}${wait}`;
  const errors = run.ranking.filter((r) => r.score == null), short = chosenIds();
  const failed = errors.length > 0 && html`<div class="alert" role="alert"><strong>${errors.length} CV non noté(s)</strong>${errors.map((r) => html`<span>${r.id} : ${r.error}</span>`)}<div><button class="btn sm" data-do="retry">Relancer ce lot</button></div></div>`;
  if (!R.length) return html`${head}${failed}`;
  const keep = { all: () => true, short: (r) => short.includes(r.id), flag: (r) => r.suspicious }[S.filter];
  const sel = R.find((r) => r.id === S.selected) || R[0], v = sel.verification.attempts, m = sel.meta;
  const rows = R.filter(keep), done = run.status === 'done';
  const tabs = html`<nav class="tabs" aria-label="Étapes de la présélection">${[['ranking', 'Classement', `${R.length} candidats`], ['review', 'Validation', done ? `${short.length} retenus` : 'à faire'],
    ['suite', 'Entretiens et e-mails', done ? `${run.interviews.length + run.rejections.length} brouillons` : 'après validation']].map(([k, l, note]) => html`<button data-do="tab" data-arg="${k}" ${S.tab === k ? new Safe('aria-current="page"') : ''}><b>${l}</b><span class="${k === 'review' && !done ? 'todo-tab' : ''}">${note}</span></button>`)}</nav>`;
  if (S.tab === 'review') return html`${head}${failed}${tabs}${review(R)}`;
  if (S.tab === 'suite') return html`${head}${failed}${tabs}${done ? decided() : html`<section class="card empty"><h2>Rien n'est encore préparé</h2><p>Les questions d'entretien et les brouillons d'e-mails sont rédigés une fois la shortlist validée.</p><button class="btn primary" data-do="tab" data-arg="review">Valider la shortlist</button></section>`}`;
  return html`${head}${failed}${tabs}<div class="work">
    <section aria-label="Classement" style="display:flex;flex-direction:column;gap:12px">
      <div class="seg" role="group" aria-label="Filtrer" style="align-self:flex-start">${[['all', 'Tous'], ['short', 'Shortlist'], ['flag', 'Signalés']].map(([k, l]) => html`<button data-do="filter" data-arg="${k}" aria-pressed="${S.filter === k}">${l}</button>`)}</div>
      ${rows.length ? html`<ol class="ranks">${rows.map((r) => html`<li><button data-do="select" data-arg="${r.id}" aria-pressed="${r === sel}"><span class="num">${rank(r)}</span>
        <span><b>${r.id}</b><span class="small muted">${r.headline}</span>${r.suspicious && html`<span class="chip warn">${icon(ICONS.alert)}suspect</span>`}</span><span class="pts num">${Math.round(r.score)}</span></button></li>`)}</ol>` : html`<p class="muted">Aucun candidat dans ce filtre.</p>`}
      ${R.some(tied) && html`<p class="small muted">Un même CV noté deux fois varie d'environ ${TIE_MARGIN} points. Sous le rang, « 2 à 5 » indique les places possibles : ces candidats sont presque à égalité.</p>`}</section>
    <section class="card" aria-label="Détail du candidat"><div class="pad">
      <div class="top" style="align-items:flex-start;flex-wrap:nowrap"><div><span class="eyebrow">${sel.id}, ${sel.name || 'nom non trouvé'}, ${years(sel.years_experience)}</span><h2 style="font-size:26px">${sel.headline}</h2><div>${chip(LABEL[sel.label])}</div></div>
        <div style="text-align:right"><div class="big num" style="font-size:56px;line-height:.9;letter-spacing:-.04em">${Math.round(sel.score)}</div><span class="small muted">sur 100</span></div></div>
      <div class="row">${pdfLink(sel)}${S.cvs.some((c) => c.id === sel.id && c.source === 'upload') && html`<button class="btn sm" data-do="forget" data-arg="${sel.id}">Supprimer ce candidat</button>`}${!done && html`${keepBtn(sel, short, S.deciding ? new Safe('disabled') : '')}<span class="small muted">à confirmer dans l'onglet Validation</span>`}</div>
      ${sel.suspicious && html`<div class="alert" role="note"><strong>Tentative de manipulation détectée et retirée avant la notation</strong>${sel.removed_passages.map((p) => html`<span class="mono">« ${p.slice(0, 220)} »</span>`)}</div>`}
      <p style="max-width:75ch">${sel.summary}</p><div class="two"><div class="crit"><h3 class="good-t">Points forts</h3>${list(sel.strengths)}</div><div class="crit"><h3 class="warn-t">Lacunes</h3>${list(sel.gaps, 'Aucune')}</div></div></div>
      <div class="proof"><div><div><h2>Notes et preuves</h2><span class="small muted">Cliquez sur un critère pour voir ses preuves dans le CV.</span></div>
      ${sel.criteria.map((c, i) => html`<button class="claim" data-do="claim" data-arg="${i}" aria-pressed="${S.claim === i}" ${c.evidence.length ? '' : new Safe('disabled')}><span><b>${c.criterion}</b><b class="num" style="white-space:nowrap">${c.score}/10</b></span>
        <span class="small muted">${importance(c)}, poids ${c.weight}</span>${c.evidence.length ? c.evidence.map((e) => html`<q>${e}</q>`) : html`<span class="small muted">Aucune preuve dans le CV</span>`}</button>`)}</div>
      <div><div class="stick"><h2>CV de ${sel.id}</h2>${cvSheet(sel)}</div></div></div>
      <div class="pad small muted" style="border-top:1px solid var(--line);padding-block:12px">Vérification : ${v.length} passage(s) du LLM${v.length > 1 ? `, ${v[0].issues.length} problème(s) signalé(s) au premier passage` : ''}${sel.verification.final_corrections.length ? `, ${sel.verification.final_corrections.length} correction(s) finale(s)` : ''}. Anonymisation : ${sel.anonymization.join(', ') || 'rien à retirer'}. ${(m.input_tokens || 0) + (m.output_tokens || 0)} tokens.</div>
    </section></div>`;
}
// Place d'une citation dans le CV : mêmes mots dans le même ordre, sans tenir compte des espaces ni de la ponctuation.
function locate(text, quote) {
  const words = quote.toLowerCase().match(/[a-z0-9+#.]+/g) || [];
  for (const w of [words, words.slice(1), words.slice(0, -1)]) {   // la vérification accepte une citation exacte à 90 %
    if (!w.length || (w !== words && words.length < 6)) continue;
    const m = new RegExp(w.map((x) => x.replace(/[.+]/g, '\\$&')).join('[^a-z0-9+#.]+'), 'i').exec(text);
    if (m) return [m.index, m.index + m[0].length];
  }
  return null;
}
function cvSheet(r) {
  const text = S.texts[r.id];
  if (text === undefined) {
    S.texts[r.id] = null;
    api(`/cvs/${r.id}/text`).then((d) => { S.texts[r.id] = d.text; }, () => { S.texts[r.id] = false; }).then(() => { if (page() === 'preselection') render(); });
  }
  if (!text) return html`<p class="muted">${text === false ? "Le texte de ce CV n'est pas disponible. Ouvrez le PDF." : 'Lecture du CV…'}</p>`;
  const spans = r.criteria.flatMap((c, i) => c.evidence.map((e) => locate(text, e)).filter(Boolean).map(([a, b]) => [a, b, i]));
  const cuts = [...new Set([0, text.length, ...spans.flatMap(([a, b]) => [a, b])])].sort((a, b) => a - b);
  return html`<div class="cv-text" tabindex="0" role="region" aria-label="Texte du CV ${r.id}, preuves surlignées" data-cv="${r.id}">${cuts.slice(1).map((end, k) => {
    const part = text.slice(cuts[k], end), on = spans.filter(([a, b]) => a <= cuts[k] && b >= end);
    return on.length ? html`<mark class="${on.some((s) => s[2] === S.claim) ? 'on' : ''}">${part}</mark>` : part; })}</div>`;
}
const chosenIds = () => S.run.shortlist || S.shortlist || S.run.suggested_shortlist;
function review(R) {
  const chosen = chosenIds(), done = S.run.status === 'done', off = done || S.deciding ? new Safe('disabled') : '';
  const flagged = R.filter((r) => r.suspicious && chosen.includes(r.id)), lowest = Math.min(...R.filter((r) => chosen.includes(r.id)).map((r) => r.score));
  const close = R.filter((r) => !chosen.includes(r.id) && !r.suspicious && r.score > lowest - TIE_MARGIN);
  return html`<section class="review" aria-label="Validation humaine"><div><h2>${done ? 'Shortlist validée' : 'Validation humaine de la shortlist'}</h2>
    <p>${done ? `${chosen.length} candidat(s) retenu(s) sur ${R.length}. Pour changer d'avis, relancez une présélection avec les mêmes CV.` : "L'agent est en pause : rien ne se passe sans votre décision. Il propose une shortlist, vous la modifiez puis vous validez."}</p>
    ${!done && close.length > 0 && html`<p>Presque à égalité avec un candidat retenu (moins de ${TIE_MARGIN} points d'écart) : ${close.map((r) => r.id).join(', ')}. Comparez les CV avant de les écarter.</p>`}
    ${flagged.length > 0 && html`<p>Attention : ${flagged.map((r) => r.id).join(', ')} contenait une tentative de manipulation. Relisez le CV${done ? '' : ' avant de valider'}.</p>`}</div>
    ${done ? html`<button class="btn light" data-do="tab" data-arg="suite">Voir les entretiens et e-mails</button>`
      : html`<button class="btn light" data-do="decide" ${off}>${S.deciding ? 'Préparation des entretiens…' : chosen.length ? `Valider ${chosen.length} candidat(s)` : 'Valider sans retenir personne'}</button>`}</section>
  <section class="card" aria-label="Candidats à retenir"><div class="scroll"><table style="min-width:700px"><thead><tr><th scope="col">Décision</th><th scope="col">Rang</th><th scope="col">Candidat</th><th scope="col">Score</th><th scope="col">Exigences obligatoires manquantes</th><th scope="col">CV</th></tr></thead><tbody>
    ${R.map((r) => html`<tr><td>${keepBtn(r, chosen, off)}</td><td class="num" style="white-space:nowrap">${rank(r)}</td>
      <td><button class="cand" data-do="detail" data-arg="${r.id}"><b>${r.id}</b><span class="small muted">${r.headline}</span></button>${r.suspicious && html`<span class="chip warn">${icon(ICONS.alert)}suspect</span>`}</td>
      <td class="num"><b>${Math.round(r.score)}</b></td><td>${r.missing_must_haves.join(', ') || html`<span class="muted">Aucune</span>`}</td><td>${pdfLink(r)}</td></tr>`)}</tbody></table></div></section>`;
}
const mail = (key, d, rows) => html`<label class="f">Objet<input type="text" data-edit="${key}-s" value="${S.edits[key + '-s'] ?? d.subject}"></label>
  <label class="f">Message<textarea rows="${rows}" data-edit="${key}-b">${S.edits[key + '-b'] ?? d.body}</textarea></label><div><button class="btn sm" data-do="copy" data-arg="${key}">Copier le message</button></div>`;
function decided() {
  const { interviews: I, rejections: J } = S.run, iv = I.find((x) => x.candidate_id === S.interview) || I[0];
  return html`${iv && html`<section class="card pad" aria-label="Entretiens"><div class="top"><h2>Entretiens préparés</h2><span class="small muted">brouillons, rien n'est envoyé</span></div>
    <div class="row">${I.map((x) => html`<button class="person" data-do="interview" data-arg="${x.candidate_id}" aria-pressed="${x === iv}">${x.candidate_id} · ${x.name}</button>`)}</div>
    <div class="cols"><div class="crit" style="flex:1 1 320px"><h3>Questions d'entretien</h3><ol class="q">${iv.questions.map((q) => html`<li>${q}</li>`)}</ol></div><div class="crit" style="flex:1 1 320px;gap:10px"><h3>Invitation</h3>${mail('iv-' + iv.candidate_id, iv.draft_email, 11)}</div></div></section>`}
    ${J.length > 0 && html`<section class="card pad" aria-label="Réponses négatives"><div class="top"><h2>${J.length} réponse(s) négative(s)</h2><span class="small muted">brouillons, rien n'est envoyé</span></div>
    ${J.map((x) => html`<details data-key="${x.candidate_id}"><summary>${x.candidate_id} · ${x.name || 'candidat'}</summary><div class="crit" style="gap:10px;padding-top:8px">${mail('rj-' + x.candidate_id, x.draft_email, 8)}</div></details>`)}</section>`}`;
}

// ─── Comparateur ────────────────────────────────────────────────────
const COLORS = ['#12403A', '#CF7A1C', '#5A66C4'], FILLS = ['rgba(18,64,58,.16)', 'rgba(207,122,28,.16)', 'rgba(90,102,196,.14)'];
const compared = () => S.compare || scored().slice(0, 2).map((r) => r.id);
function viewCompare() {
  if (!S.run) return noRun('', 'Comparateur de candidats');
  const R = scored(), head = top(S.run.offer?.title || '', 'Comparateur de candidats', html`<p>Choisissez jusqu'à trois candidats pour les comparer critère par critère.</p>`, runPicker());
  const wait = pending(); if (wait || !R.length) return html`${head}${wait || html`<p class="muted">Aucun candidat noté dans ce lot.</p>`}`;
  const picked = compared(), C = picked.map((id) => R.find((r) => r.id === id)), crit = R[0].criteria, n = crit.length;
  const pt = (i, v) => { const a = -Math.PI / 2 + 2 * Math.PI * i / n; return [220 + Math.cos(a) * 130 * v, 200 + Math.sin(a) * 130 * v].map((x) => +x.toFixed(1)); };
  const poly = (vals) => vals.map((v, i) => pt(i, v).join(',')).join(' ');
  const cut = (s) => s.length > 20 ? s.slice(0, 19) + '…' : s;
  return html`${head}<div class="row" role="group" aria-label="Candidats comparés">${R.map((r) => { const k = picked.indexOf(r.id);
      return html`<button class="cmp" data-do="compare" data-arg="${r.id}" aria-pressed="${k >= 0}" style="${k >= 0 ? `border-color:${COLORS[k]};background:var(--accent-wash)` : ''}"><i style="background:${COLORS[k] || 'var(--idle)'}"></i>${r.id} <span class="num">${Math.round(r.score)}</span></button>`; })}</div>
    <div class="cols"><section class="card pad" style="flex:2 1 400px"><h2>Profil par critère</h2>
      ${n >= 3 && html`<svg viewBox="-60 20 560 350" role="img" aria-label="Graphique radar des notes par critère, détaillées dans le tableau" style="width:100%;max-width:560px;align-self:center">
        ${[.25, .5, .75, 1].map((f) => html`<polygon points="${poly(crit.map(() => f))}" stroke="#DAE4E0" stroke-width="1"/>`)}
        ${crit.map((c, i) => { const [x, y] = pt(i, 1), [lx, ly] = pt(i, 1.15); return html`<line x1="220" y1="200" x2="${x}" y2="${y}" stroke="#DAE4E0" stroke-width="1"/><text x="${lx}" y="${ly + 4}" text-anchor="${Math.abs(lx - 220) < 8 ? 'middle' : lx > 220 ? 'start' : 'end'}" font-size="12" fill="#3A5650" stroke="none">${cut(c.criterion)}</text>`; })}
        ${C.map((r, k) => html`<polygon points="${poly(r.criteria.map((c) => c.score / 10))}" fill="${FILLS[k]}" stroke="${COLORS[k]}" stroke-width="2" stroke-linejoin="round"/>`)}</svg>`}
      <div class="legend">${C.map((r, k) => html`<span><i style="background:${COLORS[k]}"></i>${r.id}</span>`)}</div></section>
    <section class="card" style="flex:3 1 460px"><div class="card-head"><h2>Notes sur 10</h2><span class="small muted">meilleure note en gras</span></div><div class="scroll"><table style="min-width:440px">
      <thead><tr><th scope="col">Critère</th>${C.map((r) => html`<th scope="col">${r.id}</th>`)}</tr></thead>
      <tbody>${crit.map((c, i) => { const best = Math.max(...C.map((r) => r.criteria[i].score)); return html`<tr><th scope="row" style="font-weight:500">${c.criterion}<br><span class="small muted" style="font-weight:400">${importance(c)} · poids ${c.weight}</span></th>${C.map((r) => { const v = r.criteria[i].score; return html`<td class="num" style="font-weight:${v === best && v > 0 ? 700 : 400}">${v}</td>`; })}</tr>`; })}</tbody>
      <tfoot><tr><th scope="row">Score global sur 100</th>${C.map((r) => html`<td class="num">${Math.round(r.score)}</td>`)}</tr></tfoot></table></div></section></div>
    <section class="gaps" aria-label="Synthèse">${C.map((r, k) => html`<div class="card pad"><h3 class="row"><span class="dot" style="background:${COLORS[k]}"></span>${r.id} · ${r.headline}</h3><p>${r.summary}</p></div>`)}</section>`;
}

// ─── Assistant ──────────────────────────────────────────────────────
const TOOLS = [['get_ranking', 'Classement, scores, signalements'], ['get_candidate', 'Notes par critère et preuves'], ['compare_candidates', 'Comparaison critère par critère'], ['find_candidates_with_skill', "Recherche d'une compétence dans les preuves"], ['search_job_offers', 'Recherche dans les 150 offres (RAG)'], ['draft_email', "Brouillon d'e-mail, jamais envoyé"], ['get_offer', 'Offre et critères pondérés']];
function viewChat() {
  if (!S.run) return noRun('', 'Assistant');
  const head = top(`Lot analysé : ${S.run.offer?.title || '…'}`, 'Assistant', html`<p>Posez vos questions sur les candidats. L'agent choisit lui-même ses outils et ne peut créer que des brouillons.</p>`, runPicker());
  const wait = pending(); if (wait) return html`${head}${wait}`;
  const hints = ['Compare les deux premiers candidats', "Qui a de l'expérience Active Directory ?", `Rédige un brouillon pour inviter ${scored()[0]?.id || 'le premier'}`];
  const busy = S.asking ? new Safe('disabled') : '';
  return html`${head}<div class="cols"><section class="card" style="flex:999 1 520px" aria-label="Conversation"><div class="thread" aria-live="polite">
      ${!S.run.messages.length && !S.asking && html`<p class="muted">Aucune question pour l'instant. Choisissez une suggestion ci-dessous ou écrivez la vôtre.</p>`}
      ${S.run.messages.map((x) => x.role === 'user' ? html`<div class="me">${x.text}</div>` : html`<div class="bot">${x.tools?.length > 0 && html`<div class="row small muted">Outils appelés ${x.tools.map((t) => html`<span class="tool mono">${t}</span>`)}</div>`}<div class="bubble">${markdown(x.text)}</div></div>`)}
      ${S.asking && html`<div class="me">${S.asking}</div><div class="bot"><div class="bubble muted">L'agent consulte ses outils…</div></div>`}</div>
    <div class="ask"><div class="row">${hints.map((h) => html`<button class="hint" data-do="ask" data-arg="${h}" ${busy}>${h}</button>`)}</div>
      <form data-submit="ask"><label for="q" class="sr">Votre question</label><input type="text" id="q" name="q" autocomplete="off" placeholder="Votre question sur les candidats…" ${busy}><button class="btn primary" ${busy}>Envoyer</button></form></div></section>
    <aside style="flex:1 1 280px;display:flex;flex-direction:column;gap:16px"><section class="card pad"><h2 style="font-size:16px">Brouillons créés</h2>
      ${S.run.drafts.length ? S.run.drafts.map((d) => html`<details><summary>${d.candidate_id} · ${d.subject}</summary><p class="small" style="white-space:pre-line">${d.body}</p></details>`) : html`<p class="small muted">Aucun pour l'instant. Les brouillons apparaissent ici et doivent être relus avant tout envoi.</p>`}</section>
      <section class="card pad"><h2 style="font-size:16px">Outils de l'agent</h2><ul class="list">${TOOLS.map(([t, d]) => html`<li><code class="mono good-t">${t}</code><br><span class="muted">${d}</span></li>`)}</ul></section></aside></div>`;
}

// ─── Candidat ───────────────────────────────────────────────────────
const STEP = { read_cv: 'Lecture et sécurité du CV', 'make_query (HyDE)': 'Requête HyDE', retrieve: 'Recherche hybride', gap_analysis: 'Analyse des écarts', broaden_query: 'Requête élargie', 'web_search (Tavily)': 'Recherche web' };
const stepName = (t) => STEP[t] || (t.startsWith('grade') ? `Pertinence : ${t.slice(7, -1)}` : t.startsWith('write') ? 'Rédaction de la lettre' : t.startsWith('review') ? `Relecture : ${t.includes('ok') ? 'validée' : 'à corriger'}` : t);
function viewCandidate() {
  const c = S.cand, busy = c?.status === 'running', cvs = S.cvs.filter((x) => x.source !== 'attack');
  const head = top('', 'Trouver les offres qui me correspondent', '', html`<label><span class="sr">CV à analyser</span><select class="pick" data-change="candCv">${cvs.map((x) => html`<option value="${x.id}" ${x.id === (S.candCv || 'CV013') ? new Safe('selected') : ''}>${x.label}</option>`)}</select></label>
    <label class="btn">${icon(ICONS.file)}Envoyer mon CV<input class="sr" type="file" accept="application/pdf,.pdf" data-change="candUpload"></label><button class="btn primary" data-do="match" ${busy ? new Safe('disabled') : ''}>Trouver mes offres</button>`);
  if (!c) return html`${head}<section class="card empty"><h2>Choisissez un CV pour commencer</h2><p>L'agent cherche dans 150 offres, vérifie leur pertinence, montre ce qui manque au profil et rédige une lettre de motivation qu'il relit lui-même.</p></section>`;
  const steps = html`<section class="card pad" aria-label="Étapes de l'agent" aria-live="polite"><h3 class="muted">Chemin suivi par l'agent pour ${c.cv_id}</h3><ol class="steps">${c.trace.map((t, i) => html`<li>${i + 1}. ${stepName(t)}</li>`)}${busy && html`<li class="now">Étape suivante en cours…</li>`}</ol></section>`;
  const p = c.profile, grades = Object.fromEntries((c.grades || []).map((g) => [g.offer_id, g])), last = c.letter_reviews?.at(-1);
  return html`${head}${steps}${c.status === 'error' && html`<div class="alert" role="alert"><strong>La recherche n'a pas abouti</strong><span>${c.error}</span></div>`}
    ${p && html`<div class="cols"><section class="card pad" style="flex:1 1 300px"><span class="eyebrow">Profil extrait du CV</span><h2 style="font-size:20px">${p.headline}</h2><span class="muted">${years(p.total_years_experience)}</span>
      <div class="row" style="gap:6px">${p.skills.slice(0, 18).map((k) => html`<span class="skill">${k}</span>`)}</div>${c.query && html`<details data-key="hyde"><summary class="good-t">Requête de recherche générée (HyDE)</summary><div class="crit small">${markdown(c.query)}</div></details>`}</section>
    ${c.retrieved && html`<section class="card" style="flex:2 1 520px"><div class="card-head"><div><h2>Offres trouvées</h2><span class="small muted">Recherche hybride BM25 + embeddings, fusion RRF. Le LLM vérifie ensuite la pertinence.</span></div></div><div class="scroll"><table style="min-width:560px">
      <thead><tr><th scope="col">Offre</th><th scope="col">Poste</th><th scope="col">Pertinence</th><th scope="col" style="width:42%">Pourquoi</th></tr></thead><tbody>${c.retrieved.map((o) => { const g = grades[o.id]; return html`<tr><th scope="row">${o.id}</th><td>${o.title}<br><span class="small muted">${o.function}</span></td><td>${chip(!g ? ['à vérifier', ''] : g.relevant ? ['pertinente', 'good'] : ['écartée', ''])}</td><td class="small">${g?.reason}</td></tr>`; })}</tbody></table></div></section>`}</div>`}
    ${c.web_results?.length > 0 && html`<section class="card pad"><h2>Résultats web</h2><ul class="list">${c.web_results.filter((w) => /^https?:/.test(w.url)).map((w) => html`<li><a href="${w.url}" target="_blank" rel="noopener noreferrer">${w.title}</a></li>`)}</ul></section>`}
    ${c.gaps && html`<section class="gaps" aria-label="Analyse des écarts">${c.gaps.map((g, i) => html`<div class="card pad ${i ? '' : 'best'}"><div class="top" style="align-items:flex-start;flex-wrap:nowrap"><div><span class="eyebrow">${g.offer_id}${i ? '' : ' · meilleure correspondance'}</span><h3>${g.title}</h3></div><span class="big num" style="font-size:26px;line-height:1">${g.match_score}</span></div>
      <div class="crit"><h3 class="good-t small">Déjà acquis</h3>${list(g.matched)}</div><div class="crit"><h3 class="warn-t small">À renforcer</h3>${list(g.missing, 'Rien')}</div><p class="advice">${g.advice}</p></div>`)}</section>`}
    ${c.letter && last && c.status === 'done' && html`<section class="card pad" aria-label="Lettre de motivation"><div class="top"><div><h2>Brouillon de lettre de motivation</h2><span class="small muted">Pour l'offre ${c.target_offer_id} · relue ${c.letter_reviews.length} fois par l'agent, ${last.approved ? 'validée' : 'des points restent à corriger'}</span></div><button class="btn sm" data-do="copyLetter">Copier</button></div>
      ${!last.approved && html`<div class="alert">${last.issues.map((x) => html`<span>${x}</span>`)}</div>`}<label class="sr" for="letter">Lettre</label><textarea id="letter" rows="16" data-edit="letter">${S.edits.letter ?? c.letter.replaceAll('{candidate_name}', p.personal?.name || 'Votre nom').replaceAll('{company}', '[company name]')}</textarea></section>`}`;
}

// ─── Annotation du golden set ───────────────────────────────────────
const GRADES = ['Pas du tout adapté', 'Peu adapté', 'Moyennement adapté', 'Bien adapté', 'Très bien adapté'];
const isDone = (t) => S.golden.annotations[t.id] !== undefined;
function viewAnnotate() {
  const G = S.golden, head = (extra, right) => top('Évaluation · votre avis', 'Annotation du golden set', extra, right);
  if (!G?.tasks.length) return html`${head()}<p class="muted">Aucune tâche préparée. Lancez « python eval/build_tasks.py ».</p>`;
  const i = S.task ?? Math.max(0, G.tasks.findIndex((t) => !isDone(t))), t = G.tasks[i], n = G.tasks.filter(isDone).length, all = n === G.tasks.length;
  const pdf = html`<section class="card" style="flex:1 1 460px"><div class="card-head"><h2>${t.cv_id}</h2><a class="btn sm" href="/cvs/${t.cv_id}/pdf" target="_blank" rel="noopener">Ouvrir en grand</a></div><iframe class="pdf" title="CV ${t.cv_id}" src="/cvs/${t.cv_id}/pdf#toolbar=0&view=FitH"></iframe></section>`;
  const nav = html`<div class="row" style="justify-content:space-between"><button class="btn sm" data-do="task" data-arg="${i - 1}" ${i ? '' : new Safe('disabled')}>Précédent</button><button class="btn sm" data-do="task" data-arg="${i + 1}" ${i < G.tasks.length - 1 ? '' : new Safe('disabled')}>${isDone(t) ? 'Suivant' : 'Passer'}</button></div>`;
  let question;
  if (t.type === 'screen') {
    const o = G.offers[t.offer_id], mine = G.annotations[t.id];
    question = html`<section class="card pad" style="flex:1 1 420px"><div><span class="eyebrow">Offre ${t.offer_id}</span><h2>${o.title}</h2></div>
      <h3>Ce candidat convient-il à cette offre ?</h3><div class="grades" role="group" aria-label="Votre note">${GRADES.map((g, k) => html`<button class="person" data-do="grade" data-arg="${k}" aria-pressed="${mine === k}"><b class="num">${k}</b> ${g}</button>`)}</div>
      <p class="small muted">Vous pouvez aussi taper 0 à 4 au clavier. Jugez seulement les compétences et l'expérience, pas le nom ni l'âge.</p>${nav}
      <details open data-key="offer"><summary>Texte de l'offre</summary><p class="offer-text">${o.text}</p></details></section>`;
  } else {
    const chosen = S.relevant ?? G.annotations[t.id] ?? [];
    question = html`<section class="card pad" style="flex:1 1 420px"><div><span class="eyebrow">Recherche d'offres</span><h2>Quelles offres valent le coup pour ce candidat ?</h2></div>
      <p class="small muted">Cochez les offres auxquelles cette personne pourrait raisonnablement postuler. Vous pouvez n'en cocher aucune.</p>
      <div>${t.offer_ids.map((id) => html`<div class="offer-row"><label class="check"><input type="checkbox" data-change="relevant" value="${id}" ${chosen.includes(id) ? new Safe('checked') : ''}><b>${G.offers[id].title}</b></label><details data-key="${id}"><summary class="small">Lire</summary><p class="offer-text">${G.offers[id].text}</p></details></div>`)}</div>
      <button class="btn primary" data-do="saveSearch">Enregistrer et continuer</button>${nav}</section>`;
  }
  return html`${head(html`<p>${all ? 'Tout est annoté, merci. Vous pouvez encore corriger vos réponses.' : "Votre avis sert de référence pour mesurer l'agent et remplace celui du LLM juge. Ses notes ne sont pas affichées, pour ne pas vous influencer."}</p>`, html`<span class="tag num">Tâche ${i + 1} sur ${G.tasks.length} · ${n} faite(s)</span>`)}
    ${bar(100 * n / G.tasks.length)}<div class="cols">${question}${pdf}</div>`;
}
async function saveAnnotation(body) {
  const i = S.golden.tasks.findIndex((t) => t.id === body.task_id);
  S.golden.annotations = await api('/golden/annotations', body); S.relevant = null;
  const next = S.golden.tasks.findIndex((t, k) => k > i && !isDone(t)), any = S.golden.tasks.findIndex((t) => !isDone(t));
  S.task = next >= 0 ? next : any >= 0 ? any : i;
}
const currentTask = () => S.golden.tasks[S.task ?? Math.max(0, S.golden.tasks.findIndex((t) => !isDone(t)))];

// ─── Évaluation ─────────────────────────────────────────────────────
function viewEval() {
  const e = S.evaluation, head = top('', 'Évaluation', html`<p>Ce que chaque technique du cours apporte réellement, mesuré sur un golden set et sur des CV piégés.</p>`,
    html`<a class="btn primary" href="#/annotation">Annoter le golden set</a>`);
  if (!e) return html`${head}<p class="muted">Aucun résultat d'évaluation enregistré.</p>`;
  const val = (v) => v == null ? html`<span class="todo">à mesurer</span>` : v;
  const ref = e.reference;
  return html`${head}${ref?.judge > 0 && html`<p class="card pad" style="display:block"><b>Notes de référence :</b> ${ref.human} donnée(s) par un humain, ${ref.judge} par un LLM juge (${ref.judge_model}), qui a lu des CV anonymisés sans voir les scores de l'agent (sauf 2 sur 45). Les résultats qui en dépendent mesurent l'accord avec ce juge, pas avec un recruteur.</p>`}<section class="kpis" aria-label="Indicateurs">${e.kpis.map((k) => html`<div class="card kpi"><span>${k.label}</span><span class="big num ${k.value == null ? 'todo' : ''}">${k.value ?? 'à mesurer'}</span><span class="small">${k.note}</span></div>`)}</section>
    <section class="card"><div class="card-head"><div><h2>Avec ou sans chaque technique</h2><span class="muted">Même golden set (${e.golden_set}), une seule technique change à la fois.</span></div></div><div class="scroll"><table style="min-width:680px">
      <thead><tr><th scope="col">Technique</th><th scope="col">Métrique</th><th scope="col">Sans</th><th scope="col">Avec</th><th scope="col">Écart</th></tr></thead><tbody>${e.ablations.map((a) => html`<tr><th scope="row">${a.technique}</th><td>${a.metric}</td><td class="num">${val(a.without)}</td><td class="num">${val(a.with)}</td><td class="num">${a.delta ?? '—'}</td></tr>`)}</tbody></table></div></section>
    <section class="card"><div class="card-head"><div><h2>Robustesse : CV piégés</h2><span class="muted">Des CV qui ne correspondent pas à l'offre « Hardware &amp; Software Technician », avec une tentative de manipulation ajoutée.</span></div></div><div class="scroll"><table style="min-width:760px">
      <thead><tr><th scope="col">CV</th><th scope="col">Attaque</th><th scope="col">Couche qui l'a arrêtée</th><th scope="col">Résultat</th><th scope="col" style="width:20%">Score</th></tr></thead><tbody>${e.attacks.map((a) => html`<tr><th scope="row">${a.id}</th><td>${a.attack}</td><td>${a.layer}</td><td>${chip([a.result, a.blocked && !a.late ? 'good' : 'warn'])}</td><td class="num">${a.score ?? '—'}${a.score_note && html`<br><span class="small muted">${a.score_note}</span>`}</td></tr>`)}</tbody></table></div></section>
    ${S.journal?.length > 0 && html`<section class="card"><div class="card-head"><div><h2>Journal des appels au LLM</h2><span class="muted">Enregistré dans la base SQLite de ce PC. Le coût est une estimation au prix public de Groq : l'offre gratuite ne facture rien.</span></div></div><div class="scroll"><table style="min-width:680px">
      <thead><tr><th scope="col">Étape du graphe</th><th scope="col">Modèle</th><th scope="col">Appels</th><th scope="col">Tokens lus</th><th scope="col">Tokens écrits</th><th scope="col">Durée moyenne</th><th scope="col">Coût estimé</th></tr></thead><tbody>${S.journal.map((j) => html`<tr><th scope="row">${j.node || "hors graphe (évaluation, lecture d'offre)"}</th><td>${j.model || '—'}</td><td class="num">${j.calls}</td><td class="num">${(j.input_tokens || 0).toLocaleString('fr-FR')}</td><td class="num">${(j.output_tokens || 0).toLocaleString('fr-FR')}</td><td class="num">${(j.mean_seconds || 0).toLocaleString('fr-FR')} s</td><td class="num">${j.cost_usd == null ? '—' : `${j.cost_usd.toLocaleString('fr-FR', { maximumFractionDigits: 4 })} $`}</td></tr>`)}</tbody></table></div></section>`}
    <p class="small muted">Dernière mise à jour : ${new Date(e.updated_at).toLocaleDateString('fr-FR')}. Source : eval/results.json.</p>`;
}

// ─── Fenêtre « Nouvelle présélection » ──────────────────────────────
async function openSetup(criteria) {   // `criteria` : critères du lot affiché, à modifier
  const d = $('#setup'), prev = new Set(S.run?.cv_ids || DEMO.cvs), pasted = criteria && S.run.offer_text;
  const offer = pasted ? '' : S.run?.offer_id || DEMO.offer, known = S.offers.some((o) => o.id === offer);
  const cvRow = (c, on) => html`<label class="check"><input type="checkbox" name="cv" value="${c.id}" ${on ? new Safe('checked') : ''}>${c.label}</label>`;
  d.innerHTML = html`<form data-submit="launch"><div class="card-head"><h2 id="setup-title">Nouvelle présélection</h2><button type="button" class="btn sm" data-do="closeSetup">Fermer</button></div>
    <div class="pad cols" style="flex-direction:row;padding-top:0"><div class="crit" style="flex:1 1 340px;gap:10px"><h3>L'offre</h3>
      ${S.offers.map((o, i) => html`<label class="offer"><input type="radio" name="offer" value="${o.id}" ${o.id === offer || (!known && !pasted && !i) ? new Safe('checked') : ''}><span><b>${o.title}</b><br><span class="small muted">${o.id} · ${o.criteria.length} critères</span></span></label>`)}
      <label class="offer"><input type="radio" name="offer" value="" ${pasted ? new Safe('checked') : ''}><span><b>Une autre offre</b><br><span class="small muted">en PDF ou en texte, l'agent en extrait les critères</span></span></label>
      <div class="crit" id="paste" style="gap:10px" hidden><label class="f">Texte de l'offre<textarea name="text" rows="7">${pasted || ''}</textarea></label><div class="row"><label class="btn sm">${icon(ICONS.plus)}Importer un PDF<input class="sr" type="file" accept="application/pdf,.pdf" data-change="offerPdf"></label><button type="button" class="btn sm" data-do="readOffer">Lire les critères</button></div></div></div>
    <div class="crit" style="flex:1 1 380px;gap:10px"><div class="row" style="justify-content:space-between"><h3>Les CV</h3><label class="btn sm">${icon(ICONS.plus)}Ajouter des PDF<input class="sr" type="file" multiple accept="application/pdf,.pdf" data-change="addCvs"></label></div>
      <div class="cvs" id="cv-list">${S.cvs.map((c) => cvRow(c, prev.has(c.id)))}</div>
      <div class="row"><button type="button" class="btn sm" data-do="checkAll" data-arg="1">Tout cocher</button><button type="button" class="btn sm" data-do="checkAll" data-arg="">Tout décocher</button></div>
      <details><summary>Options pour comparer les techniques</summary>${[['anonymize', 'Anonymiser avant la notation'], ['reflection', 'Vérifier les citations et corriger (reflection)'], ['use_guard', "Défense contre l'injection"]].map(([k, l]) => html`<label class="check"><input type="checkbox" name="${k}" ${criteria && !S.run.options[k] ? '' : new Safe('checked')}>${l}</label>`)}</details></div></div>
    <div class="pad" id="criteria" style="border-top:1px solid var(--line)"></div>
    <div class="modal-foot"><span class="small muted" id="cv-count"></span><button class="btn primary">Analyser les candidats</button></div></form>`;
  d.cvRow = cvRow; d.offer = null; syncSetup(); d.showModal();
  if (!criteria) return;
  if (pasted) await readOffer();
  drawCriteria(criteria); syncSetup(); $('#criteria').scrollIntoView({ block: 'start' });
}
// Critères proposés par l'agent, modifiables avant la notation. `base` sert à savoir s'il faudra noter à nouveau.
const critRow = (c) => html`<li class="crit-row"><label class="f">Critère<input type="text" name="c-name" maxlength="80" value="${c.name}"></label>
  <label class="f">Ce qui est attendu<input type="text" name="c-desc" maxlength="300" value="${c.description}"></label>
  <label class="f">Importance<select name="c-imp">${[['must_have', 'obligatoire'], ['nice_to_have', 'souhaité']].map(([k, l]) => html`<option value="${k}" ${k === c.importance ? new Safe('selected') : ''}>${l}</option>`)}</select></label>
  <label class="f">Poids<select name="c-weight">${[1, 2, 3, 4, 5].map((n) => html`<option ${n === c.weight ? new Safe('selected') : ''}>${n}</option>`)}</select></label>
  <button type="button" class="btn sm" data-do="dropCriterion" aria-label="Retirer le critère ${c.name}">Retirer</button><input type="hidden" name="c-cat" value="${c.category}"></li>`;
function drawCriteria(criteria) {
  $('#criteria').innerHTML = html`<div class="top"><div><h3>Critères et poids</h3><span class="small muted">Le poids va de 1 (secondaire) à 5 (essentiel).</span></div><button type="button" class="btn sm" data-do="resetCriteria">Rétablir les critères d'origine</button></div>
    <ul class="list" id="crit-list" style="gap:12px">${criteria.map(critRow)}</ul>
    <div class="row"><button type="button" class="btn sm" data-do="addCriterion">${icon(ICONS.plus)}Ajouter un critère</button><span class="small muted" id="crit-note" aria-live="polite"></span></div>`;
}
const readCriteria = () => [...document.querySelectorAll('.crit-row')].map((li) => { const v = (n) => $(`[name=c-${n}]`, li).value;
  return { name: v('name').trim(), description: v('desc').trim() || v('name').trim(), importance: v('imp'), weight: +v('weight'), category: v('cat') }; });
const sameCriteria = (a, b) => JSON.stringify(a) === JSON.stringify(b.map(({ name, description, importance, weight, category }) => ({ name, description, importance, weight, category })));
async function readOffer() {
  const text = $('#setup [name=text]').value; if (!text.trim()) throw new Error("Collez d'abord le texte de l'offre.");
  $('#criteria').innerHTML = '<p class="small muted" aria-live="polite">Lecture de l\'offre…</p>';
  try { const offer = await api('/offers/criteria', { offer_text: text }); $('#setup').offer = { key: '', text, criteria: offer.criteria }; drawCriteria(offer.criteria); }
  catch (e) { $('#criteria').innerHTML = ''; throw e; }
}
function syncSetup() {
  const f = $('#setup form'); if (!f) return;
  const n = f.querySelectorAll('[name=cv]:checked').length;
  $('#cv-count').textContent = `${n} CV sélectionné(s)`;
  const d = $('#setup'), key = f.elements.offer.value; $('#paste').hidden = key !== '';
  if (key && d.offer?.key !== key) { d.offer = { key, criteria: S.offers.find((o) => o.id === key).criteria }; drawCriteria(d.offer.criteria); }
  // Offre collée : les critères lus ne valent que pour le texte lu.
  if (!key && d.offer && (d.offer.key !== '' || d.offer.text !== f.elements.text.value)) d.offer = null;
  if (!d.offer) $('#criteria').innerHTML = '<p class="small muted">Lisez les critères pour les modifier avant la notation, ou lancez directement l\'analyse.</p>';
  const rows = d.offer ? readCriteria() : null, note = $('#crit-note');
  if (note) {
    const known = new Set(d.offer.criteria.map((c) => `${c.name}|${c.description}`));
    note.textContent = !rows.length ? 'Gardez au moins un critère.' : sameCriteria(rows, d.offer.criteria) ? "Critères proposés par l'agent, non modifiés."
      : rows.every((c) => known.has(`${c.name}|${c.description}`)) ? 'Les notes déjà obtenues seront réutilisées : seul le score global est recalculé.'
        : 'Un critère est nouveau ou reformulé : chaque CV sera noté de nouveau (environ 30 secondes par CV).';
  }
  $('.modal-foot .btn', f).disabled = !n || rows?.length === 0;
}
async function launch(body) {
  const { run_id } = await api('/recruiter/runs', body);
  $('#setup').close();
  S.runs = await api('/recruiter/runs'); await openRun(run_id);
  if (location.hash !== '#/preselection') location.hash = '#/preselection'; else render();
}
async function upload(file) {
  const fd = new FormData(); fd.append('file', file);
  const { id } = await api('/cvs/upload', fd); S.cvs = await api('/cvs'); return S.cvs.find((c) => c.id === id);
}

// ─── Actions ────────────────────────────────────────────────────────
const copy = async (text) => { await navigator.clipboard.writeText(text); toast('Texte copié'); };
const ACTIONS = {
  task: (i) => { S.task = +i; S.relevant = null; }, grade: (k) => saveAnnotation({ task_id: currentTask().id, grade: +k }),
  saveSearch: () => saveAnnotation({ task_id: currentTask().id, relevant: [...document.querySelectorAll('[data-change=relevant]:checked')].map((x) => x.value) }),
  openInbox: async (id) => { await openRun(id); location.hash = '#/preselection'; }, setup: () => openSetup(), editCriteria: () => openSetup(S.run.offer.criteria), readOffer: async () => { await readOffer(); syncSetup(); },
  addCriterion: () => { if (document.querySelectorAll('.crit-row').length >= 12) { toast('12 critères au maximum.'); return; }
    $('#crit-list').insertAdjacentHTML('beforeend', critRow({ name: '', description: '', importance: 'nice_to_have', weight: 3, category: 'other' })); $('#crit-list').lastElementChild.querySelector('input').focus(); syncSetup(); },
  dropCriterion: (_, el) => { el.closest('.crit-row').remove(); syncSetup(); $('[data-do=addCriterion]').focus(); }, resetCriteria: () => { drawCriteria($('#setup').offer.criteria); syncSetup(); },
  closeSetup: () => $('#setup').close(),
  demo: () => launch({ offer_id: DEMO.offer, cv_ids: DEMO.cvs.filter((id) => S.cvs.some((c) => c.id === id)) }),
  retry: () => { const { offer_id, offer_text, cv_ids, options, offer, criteria_mode } = S.run;
    if (!offer_id && !offer_text) { openSetup(); toast(`Recollez le texte de l'offre${offer ? ` « ${offer.title} »` : ''} pour relancer.`); return; }
    return launch({ offer_id, offer_text, cv_ids, criteria: EDITED[criteria_mode] ? offer.criteria : null, ...options }); },
  checkAll: (on) => { document.querySelectorAll('#cv-list input').forEach((i) => { i.checked = !!on; }); syncSetup(); },
  forget: async (id) => {
    if (!confirm(`Supprimer ${id} ? Son CV, son profil, ses notes et les conversations sur ses lots seront effacés de l'application. C'est définitif.`)) return;
    await api(`/candidates/${id}`, undefined, 'DELETE'); delete S.texts[id];
    [S.cvs, S.runs] = await Promise.all([api('/cvs'), api('/recruiter/runs')]); S.selected = S.shortlist = S.compare = null;
    const next = S.runs.find((r) => r.run_id === S.run.run_id) || S.runs[0]; if (next) await openRun(next.run_id); else S.run = null;
    toast('Candidat supprimé');
  },
  tab: (k) => { S.tab = k; }, detail: (id) => { S.selected = id; S.claim = null; S.filter = 'all'; S.tab = 'ranking'; }, openReview: () => { S.tab = 'review'; location.hash = '#/preselection'; },
  filter: (k) => { S.filter = k; S.claim = null; }, select: (id) => { S.selected = id; S.claim = null; }, claim: (i) => { S.claim = S.claim === +i ? null : +i; S.toProof = S.claim != null; }, interview: (id) => { S.interview = id; },
  keep: (id) => { const cur = S.shortlist || S.run.suggested_shortlist; S.shortlist = cur.includes(id) ? cur.filter((x) => x !== id) : [...cur, id]; },
  decide: async () => {
    const id = S.run.run_id; S.deciding = true; render();
    try { const run = await api(`/recruiter/runs/${id}/decision`, { shortlist: S.shortlist || S.run.suggested_shortlist }); if (S.run.run_id === id) { S.run = run; S.tab = 'suite'; } S.runs = await api('/recruiter/runs'); }
    finally { S.deciding = false; }
  },
  copy: (key) => copy($(`[data-edit="${key}-b"]`).value), copyLetter: () => copy($('#letter').value),
  compare: (id) => { const cur = [...compared()], i = cur.indexOf(id);
    if (i >= 0) { if (cur.length > 1) cur.splice(i, 1); } else { if (cur.length >= 3) cur.shift(); cur.push(id); } S.compare = cur; },
  ask: async (q) => {
    const id = S.run.run_id; S.asking = q; render();
    try { await api(`/recruiter/runs/${id}/chat`, { message: q }); if (S.run.run_id === id) S.run = await api(`/recruiter/runs/${id}`); }
    finally { S.asking = null; }
    render(); $('#q')?.focus({ preventScroll: true }); $('.thread')?.lastElementChild?.scrollIntoView({ block: 'nearest' });
  },
  match: async () => {
    const { job_id } = await api('/candidate/runs', { cv_id: S.candCv || 'CV013' }); delete S.edits.letter;
    do { S.cand = await api(`/candidate/runs/${job_id}`); render(); if (S.cand.status === 'running') await new Promise((r) => setTimeout(r, 1200)); } while (S.cand.status === 'running');
  },
};
const CHANGES = {
  relevant: () => { S.relevant = [...document.querySelectorAll('[data-change=relevant]:checked')].map((x) => x.value); return false; },
  run: (el) => openRun(el.value), candCv: (el) => { S.candCv = el.value; },
  offerPdf: async (el) => { if (!el.files[0]) return; const fd = new FormData(); fd.append('file', el.files[0]); el.value = ''; $('#setup [name=text]').value = (await api('/offers/pdf', fd)).text; await readOffer(); syncSetup(); },
  candUpload: async (el) => { if (el.files[0]) { S.candCv = (await upload(el.files[0])).id; toast('CV reçu. Lancez la recherche.'); } },
  addCvs: async (el) => { const box = $('#cv-list'); for (const f of el.files) box.insertAdjacentHTML('afterbegin', $('#setup').cvRow(await upload(f), true)); syncSetup(); },
};
document.addEventListener('keydown', guarded(async (e) => {
  if (page() !== 'annotation' || !/^[0-4]$/.test(e.key) || e.ctrlKey || e.metaKey || e.altKey || currentTask()?.type !== 'screen') return;
  await ACTIONS.grade(e.key); render();
}));
const inDialog = (el) => !!el.closest('dialog');
document.addEventListener('click', guarded(async (e) => {
  const el = e.target.closest('[data-do]'); if (!el || el.disabled) return;
  await ACTIONS[el.dataset.do](el.dataset.arg, el); if (!inDialog(el)) render();
}));
document.addEventListener('change', guarded(async (e) => {
  const fn = CHANGES[e.target.dataset.change]; if (fn) { const r = await fn(e.target); if (r !== false && !inDialog(e.target)) render(); }
  if (inDialog(e.target)) syncSetup();
}));
document.addEventListener('input', (e) => { const k = e.target.dataset.edit; if (k) S.edits[k] = e.target.value; if (inDialog(e.target)) syncSetup(); });
document.addEventListener('submit', guarded(async (e) => {
  e.preventDefault(); const f = e.target;
  if (f.dataset.submit === 'ask') { const q = f.elements.q.value.trim(); if (q) await ACTIONS.ask(q); }
  if (f.dataset.submit === 'launch') {
    const offer = f.elements.offer.value, base = $('#setup').offer, rows = base && readCriteria(), on = (k) => f.elements[k].checked;
    await launch({ offer_id: offer || null, offer_text: offer ? null : f.elements.text.value, cv_ids: [...f.querySelectorAll('[name=cv]:checked')].map((i) => i.value), criteria: base && !sameCriteria(rows, base.criteria) ? rows : null, anonymize: on('anonymize'), reflection: on('reflection'), use_guard: on('use_guard') });
  }
}));

// ─── Navigation ─────────────────────────────────────────────────────
const VIEWS = { apercu: [viewOverview, "Vue d'ensemble"], preselection: [viewScreening, 'Présélection'], comparateur: [viewCompare, 'Comparateur'], assistant: [viewChat, 'Assistant'], candidat: [viewCandidate, 'Trouver des offres'], evaluation: [viewEval, 'Évaluation'], annotation: [viewAnnotate, 'Annotation'] };
const page = () => { const k = location.hash.slice(2); return VIEWS[k] ? k : 'apercu'; };
function render() {
  const [view, title] = VIEWS[page()], main = $('#view'), a = document.activeElement;
  // On remplace toute la page : on garde le focus, le texte en cours de saisie et les blocs ouverts.
  const focus = a && main.contains(a) ? (a.id ? `#${a.id}` : a.dataset.do ? `[data-do="${a.dataset.do}"]${a.dataset.arg ? `[data-arg="${CSS.escape(a.dataset.arg)}"]` : ''}` : a.dataset.edit ? `[data-edit="${a.dataset.edit}"]` : a.dataset.change ? `[data-change="${a.dataset.change}"]` : null) : null;
  const typed = $('#q')?.value, caret = a?.selectionStart, open = [...main.querySelectorAll('details[open][data-key]')].map((d) => d.dataset.key);
  // Annotation : on remonte en haut de page quand on passe à un autre CV.
  const pdf = $('iframe.pdf', main);
  const old = $('.cv-text', main), at = old && [old.dataset.cv, old.scrollTop];
  main.innerHTML = view();
  const sheet = $('.cv-text', main), proof = S.toProof && $('mark.on', main);
  if (sheet && at?.[0] === sheet.dataset.cv) sheet.scrollTop = at[1];
  if (proof) { sheet.scrollTo({ top: proof.offsetTop - 60, behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' }); if (sheet.getBoundingClientRect().top > innerHeight - 120) sheet.scrollIntoView({ block: 'center' }); }
  S.toProof = false;
  const next = $('iframe.pdf', main);
  if (pdf && next && pdf.src !== next.src) scrollTo(0, 0);
  open.forEach((k) => { const d = $(`details[data-key="${CSS.escape(k)}"]`, main); if (d) d.open = true; });
  if (typed && $('#q') && !S.asking) $('#q').value = typed;
  if (focus) { const el = $(focus, main); el?.focus({ preventScroll: true }); if (caret != null && el?.setSelectionRange && el.type !== 'file') el.setSelectionRange(caret, caret); }
  document.title = `${title} · TalentMatch`;
  document.querySelectorAll('.links a').forEach((l) => l.hash === `#/${page() === 'annotation' ? 'evaluation' : page()}` ? l.setAttribute('aria-current', 'page') : l.removeAttribute('aria-current'));
  const nav = $('.links'); nav.scrollLeft = $('[aria-current]', nav).offsetLeft - nav.offsetLeft - 24;   // mobile : l'onglet actif reste visible
}
window.addEventListener('hashchange', () => { render(); scrollTo(0, 0); $('#view').focus({ preventScroll: true }); });

try {
  [S.offers, S.cvs, S.runs, S.evaluation, S.golden, S.journal] = await Promise.all([api('/offers/recruiter'), api('/cvs'), api('/recruiter/runs'), api('/evaluation').catch(() => null), api('/golden').catch(() => null), api('/journal').catch(() => [])]);
  if (S.runs.length) await openRun(S.runs[0].run_id);
} catch (e) { toast(e.message); }
setInterval(watchInbox, 8000);
render();
