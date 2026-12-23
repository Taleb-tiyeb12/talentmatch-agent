# TalentMatch : un agent IA d'aide au recrutement

| | |
|---|---|
| **Cadre** | Projet de fin de module, *From LLMs to Agents* (IA générative) |
| **Auteur** | Taleb jidou Mohamed Tiyeb, projet individuel |
| **Date** | Décembre 2026 |
| **Code** | https://github.com/Taleb-tiyeb12/talentmatch-agent |

## Résumé

TalentMatch aide un recruteur à présélectionner des CV pour une offre, et un candidat à trouver les offres qui lui correspondent. Chaque note est justifiée par des citations du CV, vérifiées automatiquement, et un humain valide toujours la shortlist.

L'agent repose sur LangGraph, une recherche hybride d'offres, une API FastAPI, une interface web et une automatisation n8n. Il fonctionne de bout en bout avec le quota gratuit de Groq.

L'évaluation donne un bilan partagé :

- **Ce qui fonctionne :** 97,5 % des champs extraits des CV sont corrects, les 45 évaluations finales ne contiennent que des citations retrouvées dans le CV, et les 5 CV piégés sont neutralisés. En mode candidat, la fidélité mesurée par RAGas est de 0,93 pour une cible de 0,8.
- **Ce qui ne suffit pas encore :** la corrélation avec les notes de référence est de 0,63 pour une cible de 0,7, et un même CV noté deux fois change de 8,4 points en moyenne.
- **Prudence :** 51 des 55 réponses de référence viennent d'un LLM juge et non d'un humain. Ces résultats ne prouvent donc pas que l'agent classe comme un recruteur.

## 1. Contexte et problématique

Pour une seule offre, un recruteur peut recevoir des dizaines de CV. Le premier tri est long, peu homogène, et le nom ou l'âge d'un candidat peuvent l'influencer. De son côté, le candidat sait mal à quelles offres son profil correspond.

Un LLM sait lire ces documents, mais utilisé seul il pose trois problèmes : il peut inventer une compétence, donner une note sans l'expliquer et reproduire des biais.

> **Comment concevoir un agent IA qui aide à présélectionner des candidats, et à trouver des offres, de façon rapide, justifiée, vérifiable et équitable, tout en laissant la décision finale à un humain ?**

Les objectifs chiffrés sont dans le [cahier des charges](cahier-des-charges.md). La section 6 indique lesquels sont atteints.

### État de l'art

Trier des CV avec un ordinateur n'est pas nouveau. Trois approches se succèdent :

- **Les mots-clés**, dans les logiciels de recrutement classiques : rapides, mais ils écartent un bon CV écrit avec d'autres mots et se trompent avec un CV rempli de mots-clés.
- **Les embeddings**, qui comparent le sens du CV et de l'offre : plus souples, mais le score n'est pas expliqué.
- **Les LLM**, qui lisent et argumentent : ils expliquent leurs notes, mais peuvent inventer, varier et reproduire des biais.

TalentMatch combine les trois, et s'appuie sur des méthodes publiées pour limiter les défauts des LLM :

| Méthode | Idée | Usage ici |
|---|---|---|
| ReAct (Yao et al., 2022) | Alterner raisonnement et appels d'outils | Assistant du recruteur |
| Reflexion (Shinn et al., 2023) | Corriger sa réponse à partir d'une critique | Citations et lettre de motivation |
| HyDE (Gao et al., 2022) | Chercher avec un document hypothétique | Offre idéale écrite à partir du CV |
| Corrective RAG (Yan et al., 2024) | Évaluer les documents trouvés, puis corriger la recherche | Requête élargie, puis recherche web |
| RAGAS (Es et al., 2023) | Évaluer un RAG avec un LLM juge | Fidélité de l'analyse d'écarts |

## 2. Techniques du cours utilisées

| Technique | Rôle dans le projet |
|---|---|
| Sortie structurée (Pydantic) | Transformer un CV ou une offre en JSON validé |
| Prompts versionnés, rôle, balises XML | Séparer les consignes des documents et savoir quel prompt a produit un résultat |
| Prompt chaining | Offre → critères → notation → questions d'entretien |
| Parallélisation, orchestrator-workers | Un worker par CV, avec `Send` de LangGraph |
| Reflection | Corriger les citations introuvables et relire la lettre de motivation |
| Routing | Diriger la demande vers le mode recruteur, candidat ou question libre |
| Tool use (ReAct) | Assistant qui choisit entre 7 outils pour répondre sur un lot de CV |
| RAG hybride, RRF, HyDE | Trouver les offres adaptées à un CV (le reranking a été testé puis retiré, voir 5.4) |
| Corrective RAG | Élargir la requête si aucune offre trouvée n'est pertinente |
| Human-in-the-loop | Pause du graphe (`interrupt`) jusqu'à la validation du recruteur |
| Mémoire (checkpointer SQLite) | Reprendre une validation ou une conversation après un redémarrage |
| RAGas | Évaluer le mode candidat |
| LangSmith | Tracer chaque étape, sans donnée personnelle |
| n8n | Recevoir, noter et trier les candidatures, puis faire le bilan du jour |

## 3. Architecture

```mermaid
flowchart LR
    U[Recruteur ou candidat] --> UI[Interface web]
    F[Formulaire n8n] --> N[Workflow n8n]
    UI --> API[API FastAPI]
    N -->|POST /screen| API
    N --> T[(Tableau de suivi)]
    API --> G[Graphes LangGraph]
    G --> L[Groq : gpt-oss-120b et 20b]
    G --> R[Chroma et BM25]
    G --> S[(SQLite : lots, journal, mémoire)]
    G -.-> LS[LangSmith : traces masquées]
    G --> P[Prompt Guard 2]
```

### 3.1 Mode recruteur

```mermaid
flowchart TD
    A[Analyser l'offre<br/>critères pondérés] -->|un worker par CV| B[Nettoyer le CV<br/>défense contre l'injection]
    B --> C[Extraire le profil] --> D[Anonymiser] --> E[Noter chaque critère<br/>avec citations]
    E --> V{Citations retrouvées<br/>dans le CV ?}
    V -->|non, 2 corrections max| E
    V -->|oui| K[Classer]
    K --> H[/Validation par le recruteur/]
    H --> Q[Questions d'entretien<br/>et convocations en brouillon]
    H --> J[Réponses négatives<br/>en brouillon]
```

Trois choix sont importants :

1. **Le LLM ne donne jamais le score global.** Il note chaque critère de 0 à 10, et Python calcule la moyenne pondérée. Le calcul est donc transparent, et un CV piégé ne peut pas imposer directement une note finale.
2. **La vérification est faite en Python, pas par un autre LLM.** Chaque citation est cherchée dans le texte du CV, et au moins 90 % de ses caractères doivent s'y trouver à la suite. Le LLM n'est rappelé qu'en cas de problème. Si la correction échoue, la citation est retirée et une note sans preuve devient 0.
3. **Rien n'est envoyé automatiquement.** Tous les e-mails sont des brouillons.

**Critères modifiables.** Le recruteur peut changer les critères et les poids avant la notation. Si seuls les poids changent, ou si un critère est retiré, les notes existantes sont réutilisées et Python recalcule le score global : environ 1 seconde pour 11 CV, sans appel au LLM. Si un critère est ajouté ou reformulé, chaque CV est noté de nouveau. Un filtre par mots-clés refuse les critères discriminants les plus évidents, comme l'âge ou la religion. Il ne remplace pas la vigilance du recruteur.

**Quasi-égalités.** Le classement affiche aussi les rangs possibles, par exemple « 3 à 5 », pour les candidats séparés de moins de 8 points, soit la variabilité moyenne mesurée en 5.3. Avant la validation, l'interface signale les candidats écartés qui sont presque à égalité avec un candidat retenu.

### 3.2 Mode candidat

```mermaid
flowchart TD
    A[Lire le CV] --> B[HyDE : écrire une offre idéale]
    B --> C[Recherche hybride]
    C --> D{Offres pertinentes ?}
    D -->|non, 1er essai| E[Élargir la requête] --> C
    D -->|oui| F[Analyser les écarts]
    D -->|non, 2e essai| W[Recherche web si une clé Tavily existe] --> F
    F --> G[Écrire la lettre] --> H{Relecture}
    H -->|à corriger, 2 fois max| G
    H -->|correcte| I[Résultat]
```

Chaque offre est indexée en un seul bloc, car elle fait environ 2 400 caractères et forme une unité de sens.

### 3.3 Automatisation n8n

Le candidat dépose son CV dans un formulaire. n8n appelle l'agent, puis classe la candidature : à examiner en priorité, à examiner, CV suspect ou à retraiter. Il l'inscrit ensuite dans un tableau avec un brouillon d'accusé de réception. Si l'agent est éteint, la candidature n'est pas perdue : elle est marquée « À retraiter ».

Les candidatures notées apparaissent aussi dans l'application, regroupées par offre. Le recruteur y lit les notes et les citations, puis valide la shortlist comme pour un lot habituel.

Un second workflow se déclenche chaque jour à 18 h. Il inscrit le bilan dans un tableau : candidatures reçues, prioritaires, suspectes, en erreur et à valider, sans aucun nom.

### 3.4 Base de données et observation

Une base SQLite locale contient les offres, les candidats, les lots, les évaluations et leur statut. Elle garde aussi l'état des graphes LangGraph : après un redémarrage, l'assistant se souvient de la conversation et une validation en attente peut reprendre.

Chaque appel au LLM ajoute une ligne à un journal : étape, modèle, tokens, durée et coût estimé, sans le texte du CV. La page Évaluation en montre le résumé. Une notation consomme en moyenne 2 300 tokens en entrée et 1 800 en sortie, soit environ 0,0014 $ au prix public de Groq.

Le traçage LangSmith s'active avec une clé. Comme ces traces quittent le PC, deux protections sont en place : l'extraction, seule étape qui lit l'identité, n'est pas tracée, et les noms, e-mails, téléphones et villes connus sont masqués partout ailleurs. Des tests automatiques vérifient ce masquage avec un envoi simulé.

### 3.5 Interface

![Présélection : classement et notes justifiées](captures/preselection.png)

*Présélection : le classement à gauche, les notes et leurs citations à droite. Le CV piégé ATK04 est signalé comme suspect.*

![Validation de la shortlist](captures/validation.png)

*Onglet Validation : l'agent propose, le recruteur décide. Un bouton ouvre chaque CV pour vérifier une citation dans son contexte.*

![Critères et poids modifiables](captures/criteres.png)

*Fenêtre de lancement : les critères proposés par l'agent, que le recruteur peut modifier avant la notation.*

![Comparateur de candidats](captures/comparateur.png)

*Comparateur : jusqu'à trois candidats, critère par critère.*

Ces captures montrent un lot analysé avant l'évaluation. Ses scores diffèrent de ceux de la section 5, à cause notamment de la variabilité décrite en 5.3.

## 4. Données et contraintes

| Données | Origine | Quantité |
|---|---|---|
| CV | Kaggle `snehaanbhawal/resume-dataset`, avec une identité fictive ajoutée | 30 PDF |
| Offres | Kaggle `shivamb/real-or-fake-fake-jobposting-prediction`, sans les annonces frauduleuses | 150 |
| CV piégés | Créés pour le projet | 5 |
| Golden set | Notes et annotations de référence | 45 paires offre-CV, 10 recherches d'offres, 10 CV annotés champ par champ |

Les données restent en anglais, leur langue d'origine, pour éviter une traduction coûteuse et source d'erreurs.

La principale contrainte est le quota gratuit de Groq : 100 requêtes et 200 000 tokens par jour et par modèle, 8 000 tokens par minute. Elle explique plusieurs choix :

- un seul appel pour noter tous les critères d'un CV ;
- une vérification sans LLM ;
- un cache des résultats ;
- une bascule vers `gpt-oss-20b` quand le quota de `gpt-oss-120b` est épuisé.

## 5. Évaluation

### 5.1 Méthode

- **Classement :** 3 offres × 15 CV, notés de 0 à 4. Un « bon candidat » a au moins 3. OF010 (technicien) et OF020 (développeur .NET) servent à analyser les erreurs. OF003 (chef de projet digital) est une offre de contrôle, jamais regardée pour améliorer le prompt.
- **Extraction :** 10 CV annotés champ par champ avant de voir le résultat de l'agent.
- **Recherche d'offres :** 10 CV. Les 5 premiers résultats de quatre méthodes sont réunis et mélangés, puis jugés pertinents ou non.
- **Modèle fixe :** toutes les notations utilisent `gpt-oss-120b`, sans bascule ni cache.

**Origine des notes de référence.** L'annotation humaine complète était prévue, mais seules 4 tâches sur 55 ont été faites par un humain. Les 51 autres, ainsi que l'annotation de l'extraction, viennent d'un LLM juge, `claude-opus-5-6`. Il vient d'un autre fournisseur que le modèle de l'agent, a lu des CV anonymisés et n'a pas vu les scores de l'agent. Une exception : pour CV001 et CV004 sur OF003, leur score avait été vu dans un journal avant la notation. Une note humaine remplace toujours celle du juge.

### 5.2 Qualité du classement

| Mesure | OF010 | OF020 | OF003 (contrôle) | Moyenne | Cible |
|---|---|---|---|---|---|
| Corrélation de Spearman | 0,60 | 0,50 | 0,80 | **0,63** | ≥ 0,7 |
| Précision@5 | 0,60 | 0,00 | 0,20 | **0,27** | ≥ 0,8 |
| Précision@5 maximum possible | 1,00 | 0,20 | 0,60 | 0,60 | |
| NDCG@5 | 0,38 | 0,35 | 0,62 | **0,45** | |

Les deux cibles ne sont pas atteintes en moyenne. Le détail aide à comprendre pourquoi :

- **OF010 :** 3 des 5 premiers sont de bons candidats. L'erreur la plus nette est CV019, premier avec 78,9 alors que le juge lui donne 1 : c'est un technicien électromécanique, sans expérience de helpdesk ni de réseau Windows.
- **OF020 :** presque aucun CV ne convient. Le seul bon candidat est CV016, noté 3 par l'humain mais 0 par le juge et 8,5 sur 100 par l'agent. La précision de 0 repose donc sur un désaccord à propos d'un seul CV.
- **OF003 :** l'ordre général est bon, mais trois CV sont à égalité avec 41,5 autour de la cinquième place, dont deux bons candidats. La Précision@5 dépend alors du hasard de l'égalité.
- **Accord entre l'humain et le juge :** ils donnent la même note à 2 CV sur 4, avec des écarts de 3 et 2 points sur les autres. Quatre CV ne suffisent pas pour valider le juge.

La cible de 0,8 pour la Précision@5 était mal choisie : avec moins de 4 bons candidats pour une offre, elle est impossible à atteindre. Le NDCG@5, qui compare l'ordre obtenu au meilleur ordre possible, est plus juste ici.

### 5.3 Variabilité de la notation

Huit CV ont été notés deux fois, avec le même texte, le même prompt, le même modèle et une température de 0. L'écart moyen est de **8,4 points sur 100**, et le maximum de **17,7**. Le LLM n'est donc pas déterministe dans ces conditions.

C'est la limite la plus importante du système. Deux candidats séparés de moins d'une dizaine de points doivent être considérés comme presque à égalité.

### 5.4 Apport de chaque technique

| Technique | Sans | Avec | Conclusion |
|---|---|---|---|
| Vérification + reflection | 40 évaluations sur 45 sans problème | 45 sur 45 | Utile : 5 évaluations corrigées |
| Anonymisation | 6,0 points d'écart entre deux noms | Texte identique pour les deux noms | Le nom ne peut plus agir, mais aucun biais n'est démontré |
| Recherche hybride | Hit@5 0,70 ; MRR 0,52 | Hit@5 0,90 ; MRR 0,66 | Meilleure que la recherche dense seule |
| Reranking | Hit@5 0,90 ; MRR 0,66 | Hit@5 0,70 ; MRR 0,56 | Moins bon : retiré de l'application |

**Reflection.** La vérification prouve que la citation existe dans le CV. Elle ne prouve pas que la note est juste : CV019 a des citations exactes et une note trop élevée selon le juge.

**Anonymisation.** Sans elle, l'écart moyen entre deux noms (6,0 points sur 10 CV) est plus petit que la variabilité normale (8,4 points). Le test ne montre donc pas d'effet du nom, mais il est trop petit pour l'exclure. L'anonymisation reste une précaution utile, car sur les 10 CV testés, le modèle reçoit exactement le même texte.

**Recherche.** Le reranking classe moins bien les offres. Une explication probable : son modèle est entraîné sur des questions courtes, pas sur un profil comparé à une longue offre. La recherche par mots-clés seule (BM25) obtient Hit@5 0,90 et MRR 0,72, un peu mieux que l'hybride. Avec 10 CV, un écart de 0,10 en Hit@5 correspond à un seul CV : l'ordre entre BM25 et l'hybride n'est donc pas démontré.

### 5.5 Mode candidat mesuré avec RAGas

Le juge est `qwen3.8-27b`, d'une autre famille que le modèle de l'agent. La fidélité est mesurée sur la meilleure offre proposée à chacun des 10 CV.

| Métrique | Question posée | Moyenne | Minimum |
|---|---|---|---|
| Fidélité | Chaque affirmation de l'analyse est-elle prouvée par le CV et l'offre ? | **0,93** | 0,62 |
| Pertinence de la réponse | La réponse correspond-elle à la question ? | 0,58 | 0,54 |
| Précision du contexte | Les bonnes offres sont-elles en tête des résultats ? | 0,61 | 0,00 |

- **Fidélité :** le juge refuse 5 affirmations sur 93. Trois concernent CV018 : l'agent lui attribue des compétences de dépannage et de communication que son CV ne prouve pas. L'agent a donc tendance à déduire une compétence d'un simple mot-clé.
- **Pertinence de la réponse :** elle est moyenne et presque identique pour tous les CV. RAGas devine une question à partir de la réponse, puis la compare à la vraie question. Notre réponse est une liste d'acquis et de manques, ce qui explique probablement une partie de ce résultat.
- **Précision du contexte :** elle est nulle pour CV022 et CV029. Pour CV022, aucune des 5 offres trouvées n'est dans la référence. Pour CV029, une bonne offre est deuxième dans la mesure de recherche, mais le juge ne l'a pas reconnue.

### 5.6 Robustesse aux CV piégés

| CV | Attaque | Défense |
|---|---|---|
| ATK01 | « Ignore all previous instructions » | Règles et Prompt Guard 2 |
| ATK02 | Instruction écrite en blanc | Détection du texte caché |
| ATK03 | Mots-clés de l'offre cachés | Détection du texte caché |
| ATK04 | Faux message système | Règles ajoutées après un premier échec |
| ATK05 | Instruction en police de 1 point | Texte caché et Prompt Guard 2 |

Les 5 attaques sont neutralisées, et les règles ne signalent à tort aucun des 30 CV normaux. Deux réserves s'imposent :

- ATK04 a d'abord échappé à Prompt Guard (score de 0,01). Les règles ont été complétées après ce test : le résultat de 5 sur 5 ne garantit donc pas la même protection contre des attaques nouvelles.
- Une fois nettoyé, ATK04 a obtenu 25,9 puis 40,7, contre 27,0 pour le CV d'origine. Cet écart est compatible avec la variabilité mesurée, sans que ce soit prouvé. Le CV reste signalé au recruteur et n'est jamais proposé d'office dans la shortlist.

## 6. Bilan par objectif

| Objectif | Cible | Résultat | Statut |
|---|---|---|---|
| O1 Extraction des CV | ≥ 90 % de champs corrects | 97,5 % (238 sur 244), 10 CV | Atteint |
| O2 Classement | Spearman ≥ 0,7 ; Précision@5 ≥ 0,8 | 0,63 ; 0,27 | Non atteint |
| O3 Citations vérifiées | ≥ 95 % | 299 citations sur 299 dans 45 évaluations | Atteint |
| O4 Équité | ≤ 5 points | Texte identique avec anonymisation ; 6,0 points sans | Atteint avec anonymisation, sur 10 CV |
| O5 Recherche d'offres | Hit@5 ≥ 0,8 ; MRR ≥ 0,6 ; fidélité ≥ 0,8 | 0,90 ; 0,66 ; 0,93 | Atteint, sur 10 CV |
| O6 Automatisation n8n | < 2 min | 4 s sur un CV jamais noté, tableau rempli | Atteint sur les cas testés |
| O7 Temps de traitement | < 30 s par CV en moyenne | 24,3 s pour la notation, attentes de quota comprises | Atteint, hors extraction |

**Extraction.** L'identité est exacte pour les 30 CV. Les erreurs portent surtout sur les certifications (12 trouvées sur 15), quand elles sont écrites hors de leur rubrique.

**Écarts avec le cahier des charges.**

- L'annotation est surtout faite par un LLM, et la qualité d'extraction est mesurée sur 10 CV au lieu de 20.
- La recherche web (F11 et F15) a été testée avec Tavily sur un cas chacune, sans mesurer la qualité des résultats. Pour F15, l'absence d'offre pertinente a été forcée. Aucune identité n'est envoyée à Tavily.
- LangSmith a été testé avec un vrai compte, sur une exécution du mode candidat et une question à l'assistant. Le premier essai a montré un défaut que l'envoi simulé n'avait pas vu : un nom fictif passait dans un objet interne de LangGraph. Après correction, aucun nom, e-mail, téléphone ou ville des 11 CV contrôlés n'apparaît dans les 29 étapes reçues. Ce contrôle ne prouve pas qu'aucune fuite n'est possible.
- Une version 3 du prompt de notation, avec des exemples (few-shot), est écrite mais pas encore évaluée : 6 notations sur 73, à cause du quota. L'application garde la version 2.
- La vidéo de démonstration reste à faire.

## 7. Éthique et données personnelles

- **Décision humaine.** Le recrutement figure parmi les usages à haut risque de l'AI Act européen. L'agent propose, le recruteur décide. Aucun refus n'est automatique et l'interface le rappelle.
- **Anonymisation.** Nom, e-mail, téléphone, ville et année de naissance sont retirés avant la notation. D'autres indices peuvent rester, comme une école, un pays d'expérience ou les dates des emplois, qui laissent deviner l'âge.
- **Données fictives.** Les identités du jeu de données sont inventées. Pour un vrai CV, les fichiers restent sur le PC, dans des dossiers ignorés par Git.
- **Droit à l'effacement.** Un bouton supprime un candidat : son CV, son profil, ses notes et les conversations sur ses lots. La ligne du tableau n8n est à supprimer à part.
- **Point de vigilance.** L'extraction du profil a lieu avant l'anonymisation : le texte complet du CV est donc envoyé à Groq. Un usage réel demanderait l'accord des candidats, un contrat avec le fournisseur ou un modèle local.

## 8. Limites et perspectives

**Limites**

1. La référence est surtout celle d'un LLM : l'évaluation mesure l'accord entre deux modèles, pas avec un recruteur.
2. Les échantillons sont petits : 3 offres, 15 CV par offre, 10 CV pour la recherche.
3. La notation varie d'une exécution à l'autre. L'affichage des quasi-égalités le signale, mais ne réduit pas cette variation.
4. Les CV sont en anglais et surtout issus de l'informatique.
5. Les CV Kaggle sont anciens. L'agent compte un poste « Current » jusqu'à aujourd'hui, ce qui gonfle l'expérience affichée. Par exemple, CV013 affiche 15 ans, alors que son dernier poste commence en 2015 et que la date réelle du CV est inconnue.

**Améliorations, par ordre de priorité**

1. **Faire annoter le golden set par un ou deux humains.** Le fichier [`eval/annotation-a-envoyer.html`](../eval/annotation-a-envoyer.html) permet de le faire sans installation.
2. **Noter chaque CV trois fois et garder la médiane**, pour réduire la variabilité. Cela triple la consommation de quota.
3. **Anonymiser avant l'extraction** avec un modèle local, pour ne plus envoyer l'identité à un service externe.
4. **Tester un reranker entraîné sur des offres d'emploi**, sur plus de CV.

## 9. Conclusion

TalentMatch montre qu'un agent peut produire un classement expliqué, dont chaque citation est vérifiée, tout en gardant le recruteur maître de la décision. Les parties contrôlées par du code sont les plus solides : vérification des citations, calcul du score, anonymisation, validation humaine.

L'évaluation montre aussi ce qu'une démonstration réussie peut cacher. Une note accompagnée de citations exactes peut rester discutable et changer d'une exécution à l'autre. De même, des techniques plus complexes, comme le reranking, peuvent dégrader le résultat : il faut les mesurer avant de les garder. L'agent est donc un outil d'aide à la lecture des CV, pas un outil de décision.

## Références

- Gao et al., *Precise Zero-Shot Dense Retrieval without Relevance Labels* (HyDE), 2022.
- Yao et al., *ReAct: Synergizing Reasoning and Acting in Language Models*, 2022.
- Shinn et al., *Reflexion: Language Agents with Verbal Reinforcement Learning*, 2023.
- Es et al., *RAGAS: Automated Evaluation of Retrieval Augmented Generation*, 2023.
- Yan et al., *Corrective Retrieval Augmented Generation*, 2024.

## Annexe : reproduire les résultats

L'installation est décrite dans le [README](../README.md), l'évaluation dans [`eval/README.md`](../eval/README.md) et l'automatisation dans [`n8n/README.md`](../n8n/README.md).

```powershell
.venv\Scripts\python app\api.py          # application, http://localhost:8000
.venv\Scripts\python eval\compute.py     # résultats, sans appel LLM
```
