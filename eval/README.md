# Évaluation

| Étape | Commande | Appels LLM |
|---|---|---|
| 1. Préparer les tâches d'annotation | `python eval/build_tasks.py` | presque aucun (cache) |
| 2. Annoter à la main | page http://localhost:8000/#/annotation | aucun |
| 3. Noter le golden set et mesurer nom et variabilité | `python eval/run_llm.py` (reprend où il s'est arrêté) | environ 48 notations |
| 4. Calculer les résultats | `python eval/compute.py` → page Évaluation | aucun |

**Golden set :** 2 offres × 15 CV notés de 0 à 4 par un humain, et 6 CV pour lesquels il coche les offres pertinentes parmi
les 5 premiers résultats de chaque méthode de recherche (pooling, ordre mélangé). Les scores de l'agent ne sont pas affichés.

**Règles fixées avant de voir les résultats :** un « bon candidat » a une note humaine de 3 ou 4 ; le modèle est toujours
`gpt-oss-120b` ; l'effet du nom est comparé à la variabilité normale du LLM (même texte noté deux fois).

**Limites :** un seul annotateur, petit échantillon, CV anglais uniquement. Pour l'offre OF010, l'annotateur avait déjà vu
les scores de certains CV dans l'application avant d'annoter ; l'offre OF020 n'a pas ce biais.
