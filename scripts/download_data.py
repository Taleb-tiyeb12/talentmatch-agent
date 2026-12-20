"""Télécharge les deux jeux Kaggle utilisés par le projet dans data/raw/.

Prérequis : KAGGLE_USERNAME et KAGGLE_KEY dans .env.
Usage : python scripts/download_data.py
"""

import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from talentmatch.config import RAW_DIR  # noqa: E402  (charge aussi le .env)

DATASETS = [
    # (dataset Kaggle, fichier à récupérer)
    ("snehaanbhawal/resume-dataset", "Resume/Resume.csv"),
    ("shivamb/real-or-fake-fake-jobposting-prediction", "fake_job_postings.csv"),
]


def main() -> None:
    from kaggle.api.kaggle_api_extended import KaggleApi

    api = KaggleApi()
    api.authenticate()
    RAW_DIR.mkdir(parents=True, exist_ok=True)

    for dataset, file_name in DATASETS:
        target = RAW_DIR / Path(file_name).name
        if target.exists():
            print(f"déjà présent : {target.name}")
            continue
        print(f"téléchargement : {dataset} / {file_name}")
        api.dataset_download_file(dataset, file_name, path=str(RAW_DIR), quiet=False)
        # Kaggle renvoie souvent le fichier zippé, parfois dans un sous-dossier
        for zipped in RAW_DIR.rglob("*.zip"):
            with zipfile.ZipFile(zipped) as z:
                for member in z.namelist():
                    if member.endswith(".csv"):
                        (RAW_DIR / Path(member).name).write_bytes(z.read(member))
            zipped.unlink()
        for found in RAW_DIR.rglob(target.name):
            if found != target:
                found.replace(target)
        for folder in sorted(RAW_DIR.rglob("*"), reverse=True):
            if folder.is_dir() and not any(folder.iterdir()):
                folder.rmdir()
        print(f"ok : {target.name} ({target.stat().st_size / 1e6:.1f} Mo)")


if __name__ == "__main__":
    main()
