"""Faire annoter le golden set par une autre personne, sans rien installer chez elle.

  python eval/annotation_externe.py creer                    → eval/annotation-a-envoyer.html (un seul fichier)
  python eval/annotation_externe.py importer reponses.json   → data/golden/annotations.json
                                    [--remplacer]              si des annotations existent déjà
"""

import json
import sys
from pathlib import Path

from golden import ANNOTATIONS_FILE, GOLDEN_FILE, ROOT, load_jsonl

sys.path.insert(0, str(ROOT / "src"))
PAGE = ROOT / "eval" / "annotation-a-envoyer.html"

TEMPLATE = """<!doctype html>
<html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Annotation TalentMatch</title><style>
*{box-sizing:border-box}[hidden]{display:none!important}body{margin:0;background:#F4F6F9;color:#0E1726;font:15px/1.55 system-ui,sans-serif}
main{max-width:1280px;margin:auto;padding:24px 16px 60px;display:flex;flex-direction:column;gap:16px}h1{font-size:24px;margin:0}h2{font-size:18px;margin:0}
.card{background:#fff;border:1px solid #E3E8EF;border-radius:12px;padding:18px;display:flex;flex-direction:column;gap:12px;min-width:0}
.cols{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(420px,100%),1fr));gap:16px;align-items:start}
button{min-height:44px;padding:0 16px;border-radius:10px;border:1px solid #D5DCE6;background:#fff;color:inherit;font:600 14px system-ui,sans-serif;cursor:pointer}
button:disabled{opacity:.5}.grade{display:block;width:100%;text-align:left;margin-bottom:8px}.on{background:#E8EDFD;border-color:#2445D6;color:#1A33A3}
.main{background:#2445D6;border-color:#2445D6;color:#fff}.row{display:flex;flex-wrap:wrap;gap:10px;justify-content:space-between;align-items:center}
.muted{color:#556274;font-size:13px}.text{white-space:pre-line;font-size:14px;overflow-wrap:anywhere;margin:0}.bar{height:6px;background:#E3E8EF;border-radius:9px;overflow:hidden}.bar i{display:block;height:100%;background:#2445D6}
.o{border-bottom:1px solid #EEF1F5;padding:6px 0}.o label{display:flex;gap:10px;align-items:center;min-height:40px;font-weight:600;cursor:pointer}input[type=checkbox]{width:18px;height:18px;accent-color:#2445D6;flex:none}
summary{cursor:pointer;min-height:28px}:focus-visible{outline:3px solid #8FA5F5;outline-offset:2px}p{margin:0}
</style></head><body><main id="app"></main>
<script type="application/json" id="data">__DATA__</script>
<script>
const D = JSON.parse(document.getElementById('data').textContent), KEY = 'talentmatch-annotation-1';
const GRADES = ['Pas du tout adapté', 'Peu adapté', 'Moyennement adapté', 'Bien adapté', 'Très bien adapté'];
let A = {}; try { A = JSON.parse(localStorage.getItem(KEY)) || {}; } catch {}
const app = document.getElementById('app'), done = (t) => A[t.id] !== undefined;
let i = Math.max(0, D.tasks.findIndex((t) => !done(t)));
const el = (tag, props = {}, ...kids) => { const e = Object.assign(document.createElement(tag), props); e.append(...kids); return e; };
function save(id, v) { A[id] = v; try { localStorage.setItem(KEY, JSON.stringify(A)); } catch {}
  const n = D.tasks.findIndex((t, k) => k > i && !done(t)), any = D.tasks.findIndex((t) => !done(t)); i = n >= 0 ? n : any >= 0 ? any : i; draw(); scrollTo(0, 0); }
function download() { const url = URL.createObjectURL(new Blob([JSON.stringify(A, null, 1)], { type: 'application/json' }));
  const a = el('a', { href: url, download: 'reponses.json' }); document.body.append(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(url), 5000); }
function draw() {
  const t = D.tasks[i], n = D.tasks.filter(done).length, all = n === D.tasks.length, q = el('section', { className: 'card' });
  if (t.type === 'screen') { const o = D.offers[t.offer_id];
    q.append(el('h2', { textContent: 'Ce candidat convient-il au poste « ' + o.title + ' » ?' }), el('p', { className: 'muted', textContent: "Jugez seulement les compétences et l'expérience, pas le nom ni l'âge. Au clavier : 0 à 4." }));
    const g = el('div'); GRADES.forEach((l, k) => g.append(el('button', { className: 'grade' + (A[t.id] === k ? ' on' : ''), textContent: k + '  ' + l, onclick: () => save(t.id, k) }))); q.append(g);
    q.append(el('details', { open: true }, el('summary', { textContent: "Texte de l'offre" }), el('p', { className: 'text', textContent: o.text })));
  } else { q.append(el('h2', { textContent: 'Quelles offres valent le coup pour ce candidat ?' }), el('p', { className: 'muted', textContent: "Cochez celles auxquelles cette personne pourrait raisonnablement postuler. Vous pouvez n'en cocher aucune." }));
    const boxes = t.offer_ids.map((id) => { const c = el('input', { type: 'checkbox', value: id, checked: (A[t.id] || []).includes(id) });
      q.append(el('div', { className: 'o' }, el('label', {}, c, D.offers[id].title), el('details', {}, el('summary', { className: 'muted', textContent: 'Lire' }), el('p', { className: 'text', textContent: D.offers[id].text })))); return c; });
    q.append(el('button', { className: 'main', textContent: 'Enregistrer et continuer', onclick: () => save(t.id, boxes.filter((c) => c.checked).map((c) => c.value)) })); }
  const go = (d) => () => { i += d; draw(); scrollTo(0, 0); }, fill = el('i'); fill.style.width = 100 * n / D.tasks.length + '%';
  const end = el('section', { className: 'card' }, el('h2', { textContent: all ? 'Tout est fait, merci !' : 'Votre avancement est gardé dans ce navigateur' }),
    el('p', { className: 'muted', textContent: all ? 'Téléchargez vos réponses et renvoyez le fichier reponses.json à la personne qui vous a écrit.' : 'Vous pouvez fermer la page et revenir plus tard sur le même appareil. À la fin, téléchargez vos réponses et renvoyez le fichier.' }),
    el('div', {}, el('button', { className: all ? 'main' : '', textContent: 'Télécharger mes réponses (' + n + ' sur ' + D.tasks.length + ')', onclick: download })));
  app.replaceChildren(el('h1', { textContent: 'Annotation de CV' }), el('p', { className: 'muted', textContent: 'Tâche ' + (i + 1) + ' sur ' + D.tasks.length + ' · ' + n + ' faite(s). Les candidats sont fictifs. Répondez avec votre propre avis, sans utiliser une IA.' }),
    el('div', { className: 'bar' }, fill), ...(all ? [end] : []), el('div', { className: 'row' }, el('button', { textContent: 'Précédent', disabled: i === 0, onclick: go(-1) }), el('button', { textContent: 'Suivant', disabled: i === D.tasks.length - 1, onclick: go(1) })),
    el('div', { className: 'cols' }, q, el('section', { className: 'card' }, el('h2', { textContent: 'CV ' + t.cv_id }), el('p', { className: 'text', textContent: D.cvs[t.cv_id] }))), ...(all ? [] : [end]));
}
addEventListener('keydown', (e) => { const t = D.tasks[i]; if (t.type === 'screen' && /^[0-4]$/.test(e.key) && !e.ctrlKey && !e.metaKey && !e.altKey) save(t.id, +e.key); });
draw();
</script></body></html>
"""


def create() -> None:
    from talentmatch.config import PROCESSED_DIR
    from talentmatch.extract import offer_to_text, read_pdf_text

    tasks = json.loads(GOLDEN_FILE.read_text(encoding="utf-8"))
    files = {r["id"]: r["file"] for r in load_jsonl(PROCESSED_DIR / "cvs_index.jsonl")}
    offers = {o["id"]: o for o in load_jsonl(PROCESSED_DIR / "offres.jsonl")}
    wanted = {i for t in tasks for i in t.get("offer_ids", [t.get("offer_id")])}
    data = {"tasks": tasks, "cvs": {c: read_pdf_text(PROCESSED_DIR / files[c]) for c in sorted({t["cv_id"] for t in tasks})},
            "offers": {i: {"title": offers[i]["title"], "text": offer_to_text(offers[i])} for i in sorted(wanted)}}
    blob = json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")   # un texte ne peut pas fermer la balise script
    PAGE.write_text(TEMPLATE.replace("__DATA__", blob), encoding="utf-8")
    print(f"{PAGE.relative_to(ROOT)} : {PAGE.stat().st_size // 1024} Ko, {len(tasks)} tâches. Aucun score de l'agent dedans.")


def import_answers(path: Path, replace: bool) -> None:
    tasks = {t["id"]: t for t in json.loads(GOLDEN_FILE.read_text(encoding="utf-8"))}
    answers = json.loads(path.read_text(encoding="utf-8-sig"))
    for key, value in answers.items():
        t = tasks.get(key)
        ok = t and ((type(value) is int and 0 <= value <= 4) if t["type"] == "screen"
                    else isinstance(value, list) and set(value) <= set(t["offer_ids"]))
        if not ok:
            sys.exit(f"Réponse invalide pour {key} : {value}. Rien n'a été importé.")
    if ANNOTATIONS_FILE.exists() and not replace:
        sys.exit("Des annotations existent déjà. Relancez avec --remplacer pour les remplacer. Rien n'a été importé.")
    ANNOTATIONS_FILE.write_text(json.dumps(answers, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(answers)} réponses importées sur {len(tasks)}." + ("" if len(answers) == len(tasks) else " Il en manque."))


if __name__ == "__main__":
    if sys.argv[1:2] == ["creer"]:
        create()
    elif sys.argv[1:2] == ["importer"] and len(sys.argv) > 2:
        import_answers(Path(sys.argv[2]), "--remplacer" in sys.argv)
    else:
        sys.exit(__doc__)
