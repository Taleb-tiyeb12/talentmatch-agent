"""Interface Streamlit de TalentMatch (parle à l'API FastAPI).

Lancer :  streamlit run app/dashboard.py     (l'API doit tourner : python app/api.py)
"""

import os

import pandas as pd
import requests
import streamlit as st

API = os.getenv("TALENTMATCH_API", "http://127.0.0.1:8000")
TIMEOUT = 900

st.set_page_config(page_title="TalentMatch Agent", page_icon="🎯", layout="wide")


def api(method: str, path: str, **kwargs):
    try:
        r = requests.request(method, f"{API}{path}", timeout=TIMEOUT, **kwargs)
    except requests.ConnectionError:
        st.error(f"L'API ne répond pas sur {API}. Lancez d'abord : `python app/api.py`")
        st.stop()
    if r.status_code >= 400:
        st.error(f"Erreur {r.status_code} : {r.text[:500]}")
        st.stop()
    return r.json()


LABEL_ICON = {"strong match": "🟢", "possible match": "🟡", "weak match": "🔴"}

# ─── Barre latérale ─────────────────────────────────────────────────
st.sidebar.title("🎯 TalentMatch Agent")
st.sidebar.caption("Assistant de recrutement — LangGraph + n8n")
page = st.sidebar.radio("Mode", ["🧑‍💼 Recruteur", "💬 Chat avec l'agent", "🎓 Candidat", "ℹ️ À propos"])
st.sidebar.divider()
st.sidebar.info("**Aide à la décision, pas décision.** Chaque score est justifié par des citations du CV "
                "et la shortlist est toujours validée par un humain. Aucun e-mail n'est envoyé automatiquement.")


# ─── Page Recruteur ─────────────────────────────────────────────────
def page_recruiter():
    st.header("🧑‍💼 Présélection de candidats")
    offers = api("GET", "/offers/recruiter")
    cvs = api("GET", "/cvs")

    col1, col2 = st.columns([1, 1])
    with col1:
        st.subheader("1. L'offre")
        source = st.radio("Source", ["Offre préparée", "Coller une offre"], horizontal=True)
        offer_id = offer_text = None
        if source == "Offre préparée":
            choice = st.selectbox("Offre", offers, format_func=lambda o: f"{o['id']} — {o['title']}")
            offer_id = choice["id"]
            st.caption(choice["summary"])
            st.dataframe(pd.DataFrame(choice["criteria"])[["name", "category", "importance", "weight"]],
                         hide_index=True, use_container_width=True)
        else:
            offer_text = st.text_area("Texte de l'offre", height=250)

    with col2:
        st.subheader("2. Les CV")
        uploaded = st.file_uploader("Ajouter des CV (PDF)", type="pdf", accept_multiple_files=True)
        if uploaded and st.button("Envoyer les PDF"):
            for f in uploaded:
                api("POST", "/cvs/upload", files={"file": (f.name, f.getvalue(), "application/pdf")})
            st.rerun()
        labels = {c["label"]: c["id"] for c in cvs}
        default = [c["label"] for c in cvs if c["source"] == "dataset"][:8]
        chosen = st.multiselect("CV à analyser", list(labels), default=default)
        st.caption("Astuce démo : ajoutez un CV piégé (ATK…) pour voir la défense contre l'injection.")
        with st.expander("Options (pour comparer les techniques)"):
            anonymize = st.checkbox("Anonymiser avant notation", True)
            reflection = st.checkbox("Vérification + reflection des citations", True)
            use_guard = st.checkbox("Défense contre l'injection", True)

    if st.button("🚀 Analyser les candidats", type="primary", disabled=not chosen):
        with st.spinner(f"Analyse de {len(chosen)} CV (en parallèle)…"):
            st.session_state.run = api("POST", "/recruiter/runs", json={
                "offer_id": offer_id, "offer_text": offer_text, "cv_ids": [labels[c] for c in chosen],
                "anonymize": anonymize, "reflection": reflection, "use_guard": use_guard})
            st.session_state.pop("decision", None)

    run = st.session_state.get("run")
    if not run:
        return

    st.divider()
    st.subheader(f"3. Classement — {run['offer']['title']}")
    ranking = [r for r in run["ranking"] if r.get("score") is not None]
    table = pd.DataFrame([{
        "Rang": r["rank"], "CV": r["id"], "Profil": r["headline"], "Score /100": r["score"],
        "Avis": f"{LABEL_ICON.get(r['label'], '')} {r['label']}",
        "Sécurité": "⚠️ suspect" if r["suspicious"] else "✅",
        "Exigences manquantes": ", ".join(r["missing_must_haves"]) or "—",
    } for r in ranking])
    st.dataframe(table, hide_index=True, use_container_width=True, height=38 + 35 * len(table),
                 column_config={"Score /100": st.column_config.ProgressColumn(min_value=0, max_value=100, format="%.0f")})
    for r in run["ranking"]:
        if r.get("score") is None:
            st.error(f"{r['id']} : erreur — {r.get('error')}")

    for r in ranking:
        with st.expander(f"#{r['rank']} {r['id']} — {r['headline']} — {r['score']}/100"):
            if r["suspicious"]:
                st.warning("⚠️ Tentative d'injection ou texte caché détecté et retiré avant la notation :\n\n"
                           + "\n".join(f"- « {p[:200]} »" for p in r["removed_passages"]))
            st.write(r["summary"])
            c1, c2 = st.columns(2)
            c1.markdown("**Points forts**\n" + "\n".join(f"- {s}" for s in r["strengths"]))
            c2.markdown("**Lacunes**\n" + "\n".join(f"- {g}" for g in r["gaps"]))
            st.markdown("**Détail par critère** (chaque note est justifiée par une citation exacte du CV)")
            st.dataframe(pd.DataFrame([{
                "Critère": c["criterion"], "Importance": c["importance"], "Poids": c["weight"], "Note /10": c["score"],
                "Preuve (citation du CV)": " | ".join(c["evidence"]) or "—", "Justification": c["justification"],
            } for c in r["criteria"]]), hide_index=True, use_container_width=True)
            v = r["verification"]
            attempts = len(v["attempts"])
            st.caption(f"Vérification : {attempts} passage(s) LLM"
                       + (f" — {len(v['attempts'][0]['issues'])} problème(s) corrigé(s) par reflection" if attempts > 1 else "")
                       + (f" — corrections finales : {v['final_corrections']}" if v["final_corrections"] else "")
                       + f" · anonymisation : {', '.join(r['anonymization']) or 'rien à retirer'}"
                       + f" · {r['meta'].get('input_tokens', 0) + r['meta'].get('output_tokens', 0)} tokens")

    st.divider()
    st.subheader("4. Validation humaine de la shortlist")
    st.caption("Le graphe LangGraph est en pause (interrupt) : rien ne se passe sans votre décision.")
    ids = [r["id"] for r in ranking]
    shortlist = st.multiselect("Candidats retenus pour un entretien", ids, default=run["suggested_shortlist"])
    if st.button("✅ Valider la shortlist", type="primary"):
        with st.spinner("Préparation des entretiens et des brouillons…"):
            st.session_state.decision = api("POST", f"/recruiter/runs/{run['run_id']}/decision",
                                            json={"shortlist": shortlist})

    decision = st.session_state.get("decision")
    if decision:
        st.subheader("5. Entretiens et brouillons d'e-mails")
        for it in decision["interviews"]:
            with st.expander(f"🗓️ {it['candidate_id']} — {it['name']}", expanded=True):
                st.markdown("**Questions d'entretien**\n" + "\n".join(f"{i}. {q}" for i, q in enumerate(it["questions"], 1)))
                st.text_input("Objet", it["draft_email"]["subject"], key=f"s_{it['candidate_id']}")
                st.text_area("Brouillon d'invitation (non envoyé)", it["draft_email"]["body"], height=200,
                             key=f"b_{it['candidate_id']}")
        if decision["rejections"]:
            with st.expander(f"✉️ {len(decision['rejections'])} brouillon(s) de réponse négative (non envoyés)"):
                for rj in decision["rejections"]:
                    st.text_area(f"{rj['candidate_id']} — {rj['name']}", rj["draft_email"]["body"], height=160,
                                 key=f"r_{rj['candidate_id']}")


# ─── Page Chat ──────────────────────────────────────────────────────
def page_chat():
    st.header("💬 Discuter avec l'agent")
    run = st.session_state.get("run")
    if not run:
        st.info("Analysez d'abord un lot de CV dans la page **Recruteur** : l'agent répond sur ce lot.")
        return
    st.caption(f"Lot analysé : {run['offer']['title']} — {len(run['ranking'])} CV. "
               "Exemples : « Compare les deux premiers candidats », « Qui a de l'expérience Active Directory ? », "
               "« Rédige un brouillon pour inviter CV005 ».")
    history = st.session_state.setdefault("chat", [])
    for role, text, tools in history:
        with st.chat_message(role):
            st.markdown(text)
            if tools:
                st.caption("🛠️ Outils utilisés : " + " → ".join(tools))
    if prompt := st.chat_input("Votre question"):
        history.append(("user", prompt, None))
        with st.chat_message("user"):
            st.markdown(prompt)
        with st.chat_message("assistant"), st.spinner("L'agent réfléchit (ReAct)…"):
            res = api("POST", f"/recruiter/runs/{run['run_id']}/chat", json={"message": prompt})
            st.markdown(res["answer"])
            if res["tools_used"]:
                st.caption("🛠️ Outils utilisés : " + " → ".join(res["tools_used"]))
        history.append(("assistant", res["answer"], res["tools_used"]))


# ─── Page Candidat ──────────────────────────────────────────────────
def page_candidate():
    st.header("🎓 Trouver les offres qui me correspondent")
    cvs = api("GET", "/cvs")
    uploaded = st.file_uploader("Mon CV (PDF)", type="pdf")
    if uploaded and st.button("Envoyer mon CV"):
        st.session_state.cand_cv = api("POST", "/cvs/upload",
                                       files={"file": (uploaded.name, uploaded.getvalue(), "application/pdf")})["id"]
        st.rerun()
    options = [c["id"] for c in cvs if c["source"] in ("dataset", "upload")]
    default = options.index(st.session_state["cand_cv"]) if st.session_state.get("cand_cv") in options else 0
    cv_id = st.selectbox("…ou choisir un CV du jeu de données", options, index=default)

    if st.button("🔎 Trouver mes offres", type="primary"):
        with st.spinner("Recherche hybride, vérification de pertinence, analyse des écarts, rédaction…"):
            st.session_state.cand = api("POST", "/candidate/match", json={"cv_id": cv_id})
    res = st.session_state.get("cand")
    if not res:
        return

    st.caption("Chemin suivi dans le graphe : " + " → ".join(res["trace"]))
    st.subheader(f"Profil : {res['profile']['headline']}")
    st.write(", ".join(res["profile"]["skills"][:20]))
    with st.expander("Requête de recherche générée (HyDE)"):
        st.text(res["query"])

    st.subheader("Offres trouvées (BM25 + embeddings → RRF → reranking)")
    grades = {g["offer_id"]: g for g in res["grades"] or []}
    st.dataframe(pd.DataFrame([{
        "Offre": r["id"], "Titre": r["title"], "Domaine": r["function"], "Score rerank": r["score"],
        "Pertinente ?": "✅" if grades.get(r["id"], {}).get("relevant") else "❌",
        "Pourquoi": grades.get(r["id"], {}).get("reason", ""),
    } for r in res["retrieved"]]), hide_index=True, use_container_width=True)

    st.subheader("Analyse des écarts")
    for g in res["gaps"]:
        with st.expander(f"{g['offer_id']} — {g['title']} — {g['match_score']}/100", expanded=g == res["gaps"][0]):
            c1, c2 = st.columns(2)
            c1.markdown("**✅ Ce que vous avez déjà**\n" + "\n".join(f"- {m}" for m in g["matched"]))
            c2.markdown("**❌ Ce qui manque**\n" + "\n".join(f"- {m}" for m in g["missing"]))
            st.info(f"💡 {g['advice']}")

    st.subheader(f"Brouillon de lettre de motivation — offre {res['target_offer_id']}")
    reviews = res["letter_reviews"] or []
    if reviews:
        last = reviews[-1]
        st.caption(f"Relue {len(reviews)} fois par l'agent (reflection) — "
                   + ("✅ validée" if last["approved"] else "⚠️ points restants : " + " ; ".join(last["issues"])))
    st.text_area("Lettre", res["letter"], height=380)


# ─── Page À propos ──────────────────────────────────────────────────
def page_about():
    st.header("ℹ️ Comment fonctionne l'agent")
    st.markdown("""
**Mode recruteur (LangGraph)** — `analyser l'offre → N workers en parallèle → classer → ⏸ validation humaine →
entretiens + brouillons`. Chaque worker : défense anti-injection → extraction JSON → anonymisation →
notation par critère avec citations → vérification Python → reflection si besoin.

**Mode candidat (Corrective RAG)** — `lire le CV → HyDE → recherche hybride + rerank → le LLM juge la pertinence →
(requête élargie / web si rien) → analyse des écarts → lettre → relecture (reflection)`.

**Chat** — agent ReAct avec 7 outils (classement, détail, comparaison, recherche par compétence, offres, brouillon).

| Pattern agentique | Où |
|---|---|
| Prompt chaining | offre → critères → notation → entretiens |
| Parallélisation / Orchestrator-workers | notation des CV (`Send`) |
| Routing | routeur d'entrée, routes conditionnelles du graphe candidat |
| Reflection | citations vérifiées, lettre relue |
| Tool use | agent de chat ReAct |

**Garde-fous** : anonymisation, décision humaine (`interrupt`), e-mails en brouillon uniquement,
défense en couches contre l'injection (texte caché, règles, Prompt Guard 2, score calculé en Python).
""")


{"🧑‍💼 Recruteur": page_recruiter, "💬 Chat avec l'agent": page_chat,
 "🎓 Candidat": page_candidate, "ℹ️ À propos": page_about}[page]()
