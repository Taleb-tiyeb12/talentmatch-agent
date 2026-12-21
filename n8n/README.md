# Réception automatique des candidatures (n8n)

```mermaid
flowchart LR
    F[Formulaire] --> T[Tableau créé si absent] --> P[Préparer la demande] --> A[Agent TalentMatch<br/>POST /screen]
    A -->|réponse| S{Trier}
    A -->|échec après 3 essais| R[À retraiter]
    S --> X[CV suspect]
    S -->|score de 50 ou plus| O[À examiner en priorité]
    S --> E[À examiner]
    X & O & E & R --> L[Ligne + brouillon d'accusé] --> D[(Tableau Candidatures)]
```

Aucun e-mail n'est envoyé, aucun candidat n'est refusé et le score n'est jamais montré au candidat : le recruteur décide.

## Installation (une seule fois)

Docker Desktop doit être lancé. Depuis la racine du projet :

```powershell
docker compose -f n8n/docker-compose.yml up -d
docker exec talentmatch-n8n n8n import:workflow --input=/workflows/candidatures.json
docker exec talentmatch-n8n n8n publish:workflow --id=talentmatchCandid
```

Attendre une trentaine de secondes après la première commande, le temps que n8n démarre.

Ouvrir ensuite http://localhost:5678 et créer le compte propriétaire : il est local, il ne sert qu'à voir le workflow et le tableau.

## Utilisation

1. Lancer l'agent : `.venv\Scripts\python app\api.py`
2. Déposer un CV : http://localhost:5678/form/candidature
3. Lire le résultat dans n8n : onglet **Data tables**, tableau **Candidatures**. La colonne `cv_id` permet de retrouver le CV dans la présélection de l'application.

Une ligne « À retraiter » signifie que l'agent était éteint ou que le quota Groq était épuisé : le CV est à déposer de nouveau
(l'erreur exacte est dans la colonne `erreur`).

## Tests effectués (21/12/2026, n8n 3.6.8)

| Cas | Résultat |
|---|---|
| CV002, adapté à l'offre | 78,9 : à examiner en priorité |
| CV024, profil RH | 3,7 : à examiner |
| ATK04, CV piégé | 40,7 : CV suspect, à relire en entier |
| CV022, jamais noté (sans cache) | 16,7 : à examiner, traité en 4 s |
| Agent éteint | À retraiter, erreur enregistrée |
| Trois candidatures en même temps | Trois lignes inscrites |

Arrêter n8n : `docker compose -f n8n/docker-compose.yml down` (les données sont conservées ; l'option `-v` les efface).
