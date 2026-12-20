# TalentMatch Agent

**Assistant de recrutement basé sur un agent IA — LangGraph + n8n**

Projet de fin de module *From LLMs to Agents* (IA générative). L'agent aide :
- **le recruteur** à présélectionner des CV pour une offre, avec un score expliqué et des preuves citées du CV, une anonymisation contre les biais et une validation humaine obligatoire ;
- **le candidat** à trouver les offres qui lui correspondent, à voir ses lacunes et à obtenir un brouillon de lettre de motivation.

Le cahier des charges complet est dans [`docs/cahier-des-charges.md`](docs/cahier-des-charges.md).

> 🚧 Projet en cours de développement (jours 1 à 4 terminés : agent, API et interface).

## Structure

```
Projet-Agent-Recrutement/
├── docs/                 cahier des charges, rapport
├── data/
│   ├── raw/              données Kaggle brutes (non commitées)
│   ├── processed/        CV et offres traduits en français
│   └── golden/           jeu annoté pour l'évaluation
├── scripts/              téléchargement, préparation des données, vérifications
├── src/talentmatch/      cœur de l'agent (schémas, prompts, outils, graphes LangGraph)
├── app/                  API FastAPI + interface Streamlit
├── n8n/                  workflow n8n + docker-compose
├── eval/                 scripts et résultats d'évaluation
├── notebooks/            expérimentations
└── tests/
```

## Installation

Prérequis : [uv](https://docs.astral.sh/uv/), Git, Docker (pour n8n).

```powershell
uv venv --python 3.11 .venv
uv pip install -r requirements.txt --python .venv
Copy-Item .env.example .env   # puis remplir GROQ_API_KEY, KAGGLE_USERNAME, KAGGLE_KEY
.venv\Scripts\python scripts\check_setup.py
```

## Lancer l'application

Deux terminaux, depuis la racine du projet :

```powershell
.venv\Scripts\python app\api.py                 # API FastAPI  → http://localhost:8000/docs
.venv\Scripts\streamlit run app\dashboard.py    # Interface    → http://localhost:8501
```

Les résultats déjà calculés sont dans le cache (`data/processed/extracted/`) : la démo sur les CV fournis
ne consomme presque aucun appel LLM.

| Page | Ce qu'on y fait |
|---|---|
| 🧑‍💼 Recruteur | Choisir une offre et des CV → classement expliqué → valider la shortlist → questions d'entretien et brouillons d'e-mails |
| 💬 Chat | Poser des questions sur le lot analysé à un agent ReAct qui choisit ses outils |
| 🎓 Candidat | Trouver les offres adaptées à un CV, voir ses lacunes, obtenir une lettre de motivation relue |

## Stack

Groq (LLM) · LangChain · LangGraph · Chroma + BM25 + cross-encoder · sentence-transformers · FastAPI · Streamlit · n8n · LangSmith
