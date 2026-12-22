"""Golden set : 3 offres × 15 CV et 10 CV candidats pour la recherche d'offres."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GOLDEN_FILE = ROOT / "data" / "golden" / "tasks.json"
ANNOTATIONS_FILE = ROOT / "data" / "golden" / "annotations.json"
JUDGE_FILE = ROOT / "data" / "golden" / "judge.json"   # notes du LLM juge, avec leurs raisons
RAW_DIR = ROOT / "eval" / "raw"

# CV choisis pour couvrir tous les niveaux d'adéquation (du bon profil au métier sans rapport).
SCREENING = {
    "OF010": ["CV001", "CV002", "CV005", "CV006", "CV007", "CV009", "CV010", "CV012", "CV014", "CV017", "CV018",
              "CV019", "CV024", "CV027", "CV029"],
    "OF020": ["CV001", "CV003", "CV004", "CV008", "CV009", "CV010", "CV011", "CV013", "CV016", "CV017", "CV021",
              "CV022", "CV023", "CV025", "CV030"],
    # Offre de contrôle : ajoutée après coup, jamais regardée pour améliorer le prompt de notation.
    "OF003": ["CV001", "CV004", "CV006", "CV008", "CV011", "CV014", "CV015", "CV016", "CV020", "CV021", "CV022",
              "CV023", "CV026", "CV028", "CV030"],
}
HOLDOUT = "OF003"
SEARCH_CVS = ["CV005", "CV013", "CV020", "CV022", "CV026", "CV029", "CV008", "CV018", "CV024", "CV028"]
NAME_CVS = ["CV002", "CV005", "CV006", "CV010", "CV018", "CV001", "CV007", "CV009", "CV012", "CV019"]   # équité, sur OF010
VARIANCE_CVS = ["CV002", "CV005", "CV006", "CV009", "CV010", "CV012", "CV018", "CV019"]   # sur OF010


def load_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.open(encoding="utf-8")]
