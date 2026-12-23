# Évaluation

| Étape | Commande | Appels LLM |
|---|---|---|
| 1. Préparer les tâches d'annotation | `python eval/build_tasks.py` | presque aucun (cache) |
| 2. Annoter à la main | page http://localhost:8000/#/annotation | aucun |
| 2 bis. Compléter avec un LLM juge | `python eval/prepare_judge.py <dossier>`, le juge écrit ses réponses, puis `python eval/merge_judge.py <dossier> <modèle>` | 3 lectures par le juge |
| 3. Noter le golden set et mesurer nom et variabilité | `python eval/run_llm.py` (reprend où il s'est arrêté) | 73 notations |
| 3 bis. Même chose avec l'autre prompt | `$env:TALENTMATCH_SCORING="v3"` puis `python eval/run_llm.py` | 73 notations |
| 4. Précision de l'extraction | `python eval/extraction.py` | aucun (cache) |
| 5. RAGas sur le mode candidat | `python eval/run_ragas.py` (reprend où il s'est arrêté) | environ 90, sur le quota de Qwen |
| 6. Calculer les résultats | `python eval/compute.py` → page Évaluation | aucun |

**Origine des notes :** 4 sur 55 viennent d'un humain (`data/golden/annotations.json`), 51 d'un LLM juge, `claude-opus-5-6`
(`data/golden/judge.json`, avec une raison pour chaque note). Le juge vient d'un autre fournisseur que l'agent, a lu les CV
anonymisés et n'a pas vu les scores de l'agent, sauf ceux de CV001 et CV004 sur OF003. Une note humaine remplace toujours celle du juge.
L'annotation de l'extraction (`data/golden/extraction.json`) vient du même LLM, faite avant de voir le résultat de l'agent.

**Golden set :** 3 offres × 15 CV notés de 0 à 4, 10 CV pour lesquels on retient les offres pertinentes parmi
les 5 premiers résultats de chaque méthode de recherche (pooling, ordre mélangé), et 10 CV annotés champ par champ.

**Règles fixées avant de voir les résultats :** un « bon candidat » a une note de référence de 3 ou 4 ; le modèle est toujours
`gpt-oss-120b` ; l'effet du nom est comparé à la variabilité normale du LLM ; le prompt v3 est écrit à partir des erreurs
sur OF010 et OF020 seulement, et OF003 sert de contrôle.

## Résultats du 23/12/2026 (prompt v2)

| Mesure | OF010 (technicien) | OF020 (.NET) | OF003 (contrôle) | Moyenne | Cible |
|---|---|---|---|---|---|
| Spearman avec la référence | 0,60 | 0,50 | 0,80 | 0,63 | ≥ 0,7 : non atteinte |
| Précision@5 (maximum possible) | 0,60 (1,00) | 0,00 (0,20) | 0,20 (0,60) | 0,27 (0,60) | ≥ 0,8 : impossible avec cette référence |
| NDCG@5 | 0,38 | 0,35 | 0,62 | 0,45 | |

| Recherche d'offres (10 CV) | Hit@5 | MRR | Précision@5 |
|---|---|---|---|
| Dense | 0,70 | 0,52 | 0,24 |
| BM25 | 0,90 | 0,72 | 0,38 |
| Hybride (RRF), utilisée par l'application | 0,90 | 0,66 | 0,32 |
| Hybride + reranking | 0,70 | 0,56 | 0,20 |

- **Extraction :** 238 champs corrects sur 244 (97,5 %). Le détail des erreurs est dans `raw/extraction.json`.
- **Reflection :** 40 évaluations sur 45 sans citation à corriger au premier passage, 45 sur 45 après.
- **Nom :** 6,0 points d'écart moyen sur 10 CV sans anonymisation, contre 8,4 points entre deux notations du même texte.
- **OF020 :** le seul « bon candidat » est CV016, noté 3 par l'humain, 0 par le juge et 8,5/100 par l'agent. La précision de 0
  vient donc d'un désaccord sur un seul CV.
- **Accord humain-juge :** 2 notes identiques sur 4, et des écarts de 3 et 2 points sur les deux autres. Quatre notes ne
  suffisent pas pour valider le juge.
- **RAGas (mode candidat, 10 CV, juge Qwen) :** fidélité 0,93 (cible ≥ 0,8), pertinence de la réponse 0,58, précision du
  contexte 0,61. Le juge refuse 5 affirmations sur 93, dont 3 pour CV018. Les verdicts sont dans `raw/ragas.jsonl`.
- **Prompt v3 :** pas encore évalué (6 notations sur 73).
- **Reranking :** il dégrade la recherche, l'application ne l'utilise donc plus. L'écart entre BM25 et l'hybride (un MRR un peu
  meilleur pour BM25) est trop petit pour conclure sur 10 CV.

**Limites :** la référence est surtout celle d'un LLM, donc ces chiffres mesurent l'accord entre deux modèles, pas avec un
recruteur. Petit échantillon, CV anglais uniquement. Pour OF010, l'annotateur humain avait déjà vu les scores de certains CV
dans l'application avant d'annoter.

## Faire annoter par quelqu'un d'autre

1. `python eval/annotation_externe.py creer` produit `eval/annotation-a-envoyer.html`, un fichier unique à envoyer.
   Il s'ouvre dans un navigateur, sans installation ni connexion, et ne contient aucun score de l'agent.
2. La personne répond, puis renvoie le fichier `reponses.json` téléchargé à la fin.
3. `python eval/annotation_externe.py importer chemin\vers\reponses.json`, puis `python eval/compute.py`.
