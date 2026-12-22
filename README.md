# TalentMatch Agent

**Assistant de recrutement basé sur un agent IA — LangGraph + n8n**

Projet de fin de module *From LLMs to Agents* (IA générative). L'agent aide :
- **le recruteur** à présélectionner des CV pour une offre, avec un score expliqué et des preuves citées du CV, une anonymisation contre les biais et une validation humaine obligatoire ;
- **le candidat** à trouver les offres qui lui correspondent, à voir ses lacunes et à obtenir un brouillon de lettre de motivation.

Le cahier des charges complet est dans [`docs/cahier-des-charges.md`](docs/cahier-des-charges.md).

> L'agent, l'API, l'interface et l'automatisation n8n sont terminés. L'évaluation est faite ([résultats et limites](eval/README.md)). Le [rapport](docs/rapport.md) présente les choix, les résultats et les limites.

## Aperçu

Le projet se présente en captures d'écran. Une vidéo pourra être ajoutée plus tard, avec le [déroulé prévu](docs/script-demo.md).

**Présélection** : classement, notes justifiées par des citations du CV, CV piégé signalé.

![Présélection](docs/captures/preselection.png)

**Trouver des offres** (mode candidat) : offres adaptées, écarts et lettre de motivation.

![Mode candidat](docs/captures/candidat.png)

**Évaluation** : résultats mesurés et leurs limites.

![Évaluation](docs/captures/evaluation.png)

<details><summary>Autres écrans : vue d'ensemble, comparateur, assistant</summary>

![Vue d'ensemble](docs/captures/apercu.png)

![Comparateur](docs/captures/comparateur.png)

![Assistant](docs/captures/assistant.png)

</details>

## Structure

```
Projet-Agent-Recrutement/
├── docs/                 cahier des charges, rapport
├── data/
│   ├── raw/              données Kaggle brutes (non commitées)
│   ├── processed/        CV (PDF) et offres préparés, résultats en cache
│   └── golden/           jeu annoté pour l'évaluation
├── scripts/              téléchargement, préparation des données, vérifications
├── src/talentmatch/      cœur de l'agent (schémas, prompts, outils, graphes LangGraph)
├── app/                  API FastAPI (api.py) + interface web (web/)
├── n8n/                  workflow n8n + docker-compose
├── eval/                 scripts et résultats d'évaluation
├── notebooks/            expérimentations, exécutées et lisibles sur GitHub
└── tests/                tests automatiques, sans appel au LLM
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

Une seule commande, depuis la racine du projet :

```powershell
.venv\Scripts\python app\api.py
```

- Interface : http://localhost:8000
- Documentation de l'API : http://localhost:8000/docs

Les modèles de recherche se chargent en arrière-plan au démarrage (environ 40 secondes) : la page « Trouver des offres »
est plus lente pendant ce temps. Les résultats déjà calculés sont dans le cache (`data/processed/extracted/`), donc la
démo sur le lot d'exemple ne consomme presque aucun appel LLM. Les lots analysés, le journal des
appels et la mémoire de l'assistant sont dans une base SQLite locale (`talentmatch.sqlite`), conservée après un redémarrage.

| Page | Ce qu'on y fait |
|---|---|
| Vue d'ensemble | Indicateurs du lot, scores, exigences qui manquent le plus, état des offres |
| Présélection | Choisir une offre (ou l'importer en PDF) et des CV, modifier les critères et les poids, lire le classement justifié et ses quasi-égalités, ouvrir un CV pour vérifier une citation, valider la shortlist, relire les questions et les brouillons d'e-mails |
| Comparateur | Comparer jusqu'à trois candidats critère par critère |
| Assistant | Poser des questions sur le lot à un agent ReAct qui choisit ses outils |
| Trouver des offres | Mode candidat : offres adaptées à un CV, écarts, lettre de motivation relue par l'agent |
| Évaluation | Résultats mesurés (`eval/results.json`) et journal des appels au LLM ; ce qui n'est pas encore mesuré est indiqué comme tel |

## Tests

```powershell
.venv\Scripts\python -m pytest
```

Les tests n'appellent aucun LLM et ne consomment pas de quota. Ils vérifient les citations, le calcul du score, les
critères modifiés, le classement, l'anonymisation, la défense contre l'injection (règles et texte caché) et le parcours
du recruteur dans l'API, avec une notation simulée.

## Confidentialité

Le jeu de données fourni est fictif. Pour un CV réel : le fichier et les résultats restent sur le PC, dans des fichiers
ignorés par Git (`data/uploads/`, `data/cache_prive/`, `talentmatch.sqlite`). Le bouton « Supprimer ce candidat » les efface. Le texte du CV est en revanche envoyé à Groq pour
l'extraction, avant l'anonymisation, qui protège l'étape de notation.

## Traces LangSmith et recherche web (facultatif)

Les deux services ont une offre gratuite. Ajouter dans `.env`, puis relancer l'application :

```
LANGSMITH_TRACING=true
LANGSMITH_API_KEY=lsv2_... # https://smith.langchain.com > Settings > API Keys
LANGSMITH_ENDPOINT=...    # seulement si le compte n'est pas dans la région US (voir .env.example)
TAVILY_API_KEY=...        # https://app.tavily.com
```

L'extraction du CV n'est jamais tracée, et les données personnelles connues sont masquées dans les autres traces.

## Automatisation n8n

Un formulaire reçoit les candidatures, l'agent les note, n8n les trie et les inscrit dans un tableau de suivi.
Elles apparaissent aussi dans l'application, où le recruteur valide la shortlist.
Un second workflow écrit le bilan du jour à 18 h.
Installation et utilisation : [`n8n/README.md`](n8n/README.md).

## Stack

Groq (LLM) · LangChain · LangGraph · Chroma + BM25 · sentence-transformers · FastAPI · HTML/CSS/JS · SQLite · RAGas · LangSmith · n8n
