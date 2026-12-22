# Évaluation

| Étape | Commande | Appels LLM |
|---|---|---|
| 1. Préparer les tâches d'annotation | `python eval/build_tasks.py` | presque aucun (cache) |
| 2. Annoter à la main | page http://localhost:8000/#/annotation | aucun |
| 2 bis. Compléter avec un LLM juge | `python eval/prepare_judge.py <dossier>`, le juge écrit ses réponses, puis `python eval/merge_judge.py <dossier> <modèle>` | 3 lectures par le juge |
| 3. Noter le golden set et mesurer nom et variabilité | `python eval/run_llm.py` (reprend où il s'est arrêté) | environ 48 notations |
| 4. Calculer les résultats | `python eval/compute.py` → page Évaluation | aucun |

**Origine des notes :** 4 sur 36 viennent d'un humain (`data/golden/annotations.json`), 32 d'un LLM juge, `claude-opus-5-6`
(`data/golden/judge.json`, avec une raison pour chaque note). Le juge vient d'un autre fournisseur que l'agent, a lu les CV
anonymisés et n'a pas vu les scores de l'agent. Une note humaine remplace toujours celle du juge.

**Golden set :** 2 offres × 15 CV notés de 0 à 4, et 6 CV pour lesquels on retient les offres pertinentes parmi
les 5 premiers résultats de chaque méthode de recherche (pooling, ordre mélangé). Les scores de l'agent ne sont pas affichés.

**Règles fixées avant de voir les résultats :** un « bon candidat » a une note de référence de 3 ou 4 ; le modèle est toujours
`gpt-oss-120b` ; l'effet du nom est comparé à la variabilité normale du LLM (même texte noté deux fois).

## Résultats du 22/12/2026

| Mesure | OF010 (technicien) | OF020 (développeur .NET) | Moyenne | Cible |
|---|---|---|---|---|
| Spearman avec la référence | 0,60 | 0,50 | 0,55 | ≥ 0,7 : non atteinte |
| Précision@5 (maximum possible) | 0,60 (1,00) | 0,00 (0,20) | 0,30 (0,60) | ≥ 0,8 : impossible à atteindre avec cette référence |

| Recherche d'offres (6 CV) | Hit@5 | MRR | Précision@5 |
|---|---|---|---|
| Dense | 0,83 | 0,75 | 0,30 |
| BM25 | 1,00 | 0,78 | 0,47 |
| Hybride (RRF) | 0,83 | 0,75 | 0,37 |
| Hybride + reranking | 0,83 | 0,71 | 0,27 |

- **OF020 :** le seul « bon candidat » est CV016, noté 3 par l'humain, 0 par le juge et 8,5/100 par l'agent. La précision de 0
  vient donc d'un désaccord sur un seul CV. Avec les notes du juge seul, il n'y a aucun bon candidat et le Spearman est de 0,52.
- **Accord humain-juge :** 2 notes identiques sur 4, et des écarts de 3 et 2 points sur les deux autres. Quatre notes ne
  suffisent pas pour valider le juge.
- **OF010 :** l'agent place CV019 premier (78,9) alors que le juge lui donne 1.
- **Recherche :** sur ces 6 CV, ni l'hybride ni le reranking ne font mieux que BM25 seul. Une différence de Hit@5 de 0,17
  représente un seul CV, donc aucune méthode n'est démontrée meilleure.

**Limites :** la référence est surtout celle d'un LLM, donc ces chiffres mesurent l'accord entre deux modèles, pas avec un
recruteur. Petit échantillon, CV anglais uniquement. Pour l'offre OF010, l'annotateur avait déjà vu
les scores de certains CV dans l'application avant d'annoter ; l'offre OF020 n'a pas ce biais.

## Faire annoter par quelqu'un d'autre

1. `python eval/annotation_externe.py creer` produit `eval/annotation-a-envoyer.html`, un fichier unique à envoyer.
   Il s'ouvre dans un navigateur, sans installation ni connexion, et ne contient aucun score de l'agent.
2. La personne répond, puis renvoie le fichier `reponses.json` téléchargé à la fin.
3. `python eval/annotation_externe.py importer chemin\vers\reponses.json`, puis `python eval/compute.py`.
