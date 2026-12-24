# Première maquette du tableau de bord (21/12/2026)

> L'organisation des écrans vient de cette maquette. Le style a changé le 24/12/2026 : voir la direction « Surligneur »
> dans [`app/web/style.css`](../../app/web/style.css) et les [captures](../captures/) de l'application actuelle.

Maquette interactive des 6 écrans, construite avec les vraies données du projet (11 CV notés pour l'offre OF010,
mode candidat sur CV013). Elle a servi de référence pour l'interface de l'application (`app/web/`).

| Fichier | Écran |
|---|---|
| `Main.dc.html` | Vue d'ensemble (indicateurs, scores du lot, exigences manquantes, offres) |
| `Recruteur.dc.html` | Présélection : classement filtrable, fiche du candidat, validation humaine, entretien |
| `Comparateur.dc.html` | Comparateur de 1 à 3 candidats (radar + tableau) |
| `Assistant.dc.html` | Chat avec l'agent ReAct |
| `Candidat.dc.html` | Mode candidat : chemin de l'agent, offres, écarts, lettre |
| `Evaluation.dc.html` | Résultats d'évaluation |

**Style** : barre latérale `#0E1726`, fond `#F4F6F9`, cartes blanches bordées `#E3E8EF`, accent unique `#2445D6`,
alertes en orange (`#93370D` sur `#FEF0E6`), titres Space Grotesk, texte Inter, icônes au trait, aucun emoji.
