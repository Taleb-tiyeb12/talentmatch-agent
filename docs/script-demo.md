# Script de la démo (3 minutes)

Texte à dire : environ 300 mots, soit un peu plus de 2 minutes. Le reste du temps sert aux clics et aux attentes. Les temps d'attente ont été mesurés le 23/12/2026, avec les réponses en cache.

## Avant d'enregistrer

1. Lancer Docker Desktop, puis `docker compose -f n8n/docker-compose.yml up -d`.
2. Lancer l'agent avec `.venv\Scripts\python app\api.py` et attendre une minute, le temps de charger les modèles.
3. Ouvrir trois onglets :
   - http://localhost:8000/#/apercu
   - http://localhost:5678/form/candidature
   - http://localhost:5678, connecté, sur **Data tables → Candidatures**
4. Désactiver la traduction automatique du navigateur et les notifications. Fermer les onglets personnels.
5. Avoir sous la main le PDF `data/processed/cvs/CV002.pdf`. **Ne pas utiliser de vrai CV** : la vidéo sera publique.
6. Fermer les programmes inutiles : avec 8 Go de mémoire, l'application, Docker et l'enregistreur suffisent à remplir le PC. Attendre que le formulaire n8n s'ouvre, il répond 404 pendant son démarrage.
7. Faire une répétition complète. Elle garde les résultats en cache et rend l'enregistrement plus fluide.

## Déroulé

### 0:00 – 0:20 · Le problème

**Écran :** Vue d'ensemble.

> Bonjour, je suis Taleb jidou Mohamed Tiyeb. Un recruteur reçoit des dizaines de CV pour une seule offre. Un LLM peut l'aider, mais il peut inventer des compétences ou reproduire des biais. TalentMatch est un agent qui justifie chaque note et laisse la décision à l'humain.

### 0:20 – 0:45 · Lancer une présélection

**Écran :** Présélection → **Nouvelle présélection**. Garder l'offre « Hardware & Software Technician » et les 11 CV déjà cochés → **Analyser les candidats** (environ 5 secondes).

> Je choisis une offre et onze CV. LangGraph lance un worker par CV. Chaque CV est nettoyé, anonymisé, puis noté critère par critère. Ici, les notes étaient déjà en cache. Sans cache, il faut environ vingt secondes par CV.

### 0:45 – 1:15 · Une note justifiée, un CV piégé

**Écran :** montrer les citations de CV002, puis cliquer sur **ATK04**.

> Chaque note s'appuie sur une citation du CV, et un programme vérifie que cette citation existe vraiment. Si elle est introuvable, le LLM doit se corriger. Ce CV contient un piège : un faux message système qui déclare tous les critères remplis. L'agent l'a détecté, retiré avant la notation et signalé.

### 1:15 – 1:40 · La décision humaine

**Écran :** onglet **Validation**, cliquer sur « Retenu » pour **CV009** afin de le retirer → **Valider 4 candidat(s)** (environ 5 secondes la première fois). L'onglet **Entretiens et e-mails** s'ouvre seul : montrer les questions d'entretien.

> Le graphe est en pause : rien ne continue sans moi. Je retire un candidat et je valide. L'agent prépare alors des questions d'entretien et des e-mails, uniquement en brouillon.

### 1:40 – 1:55 · L'assistant

**Écran :** Assistant. Coller : `Compare CV002 et CV006 : qui est le plus solide en dépannage matériel ?`

> Je peux aussi interroger le lot. L'agent choisit lui-même ses outils, affichés au-dessus de la réponse.

### 1:55 – 2:15 · Le mode candidat

**Écran :** Trouver des offres → **CV013** → lancer la recherche (environ 2 secondes en cache). Montrer les offres, les écarts et la lettre.

> Côté candidat, l'agent cherche parmi cent cinquante offres avec une recherche hybride. Il montre ce qui manque au profil, puis rédige une lettre et la relit.

### 2:15 – 2:35 · L'automatisation n8n

**Écran :** formulaire → déposer `CV002.pdf` → envoyer, puis montrer la nouvelle ligne du tableau.

> Avec n8n, une candidature déposée dans ce formulaire est notée, triée et inscrite dans un tableau de suivi. Aucun candidat n'est refusé automatiquement.

### 2:35 – 3:00 · Les résultats, avec leurs limites

**Écran :** Évaluation.

> Les cinq attaques testées sont bloquées et toutes les citations sont vérifiées. En mode candidat, la fidélité mesurée par RAGas est de 0,93. Mais la corrélation avec la référence est de 0,63 pour une cible de 0,7, et cette référence vient surtout d'un LLM juge. Un même CV peut aussi varier de huit points en moyenne. TalentMatch est donc une aide à la lecture, pas un outil de décision. Merci.

## Si quelque chose bloque

| Problème | Solution |
|---|---|
| « Quota Groq épuisé » | Couper l'assistant et la validation, montrer un lot déjà validé avec le menu **Lot affiché** |
| La recherche d'offres est lente | Les modèles se chargent encore : attendre une minute |
| n8n affiche « À retraiter » | L'agent est éteint ou le quota est épuisé. Montrer une ligne déjà présente |
| La vidéo dépasse 3 minutes | Retirer l'assistant (15 secondes) |

## Questions probables du professeur

- **Pourquoi LangGraph et pas un simple prompt ?** Pour contrôler les étapes : traitement en parallèle, boucle de correction limitée à deux essais et pause pour la validation humaine.
- **Comment évitez-vous les hallucinations ?** Python vérifie que les citations existent. Cela ne prouve pas que la note est juste.
- **Pourquoi 0,63 seulement ?** L'échantillon est petit, la notation varie, et l'agent fait de vraies erreurs, comme CV019 classé premier. La référence vient surtout d'un LLM, donc le chiffre lui-même est incertain.
- **Que mesure RAGas ?** Si l'analyse des écarts est prouvée par le CV et l'offre : 0,93 sur 10 CV. Le juge refuse 5 affirmations sur 93, surtout quand l'agent déduit une compétence d'un simple mot-clé.
- **L'anonymisation supprime-t-elle les biais ?** Elle empêche le nom d'agir sur la note. Une école ou des dates peuvent encore donner des indices.
- **Le reranking est-il utile ?** Non : sur 10 CV, il classe moins bien les offres (Hit@5 de 0,70 contre 0,90). L'application ne l'utilise donc plus.
- **Que feriez-vous ensuite ?** Une annotation humaine complète, puis trois notations par CV en gardant la médiane.
