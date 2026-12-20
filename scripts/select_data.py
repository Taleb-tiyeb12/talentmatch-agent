"""Sélectionne un échantillon de CV et d'offres dans les données Kaggle brutes.

Entrée  : data/raw/Resume.csv, data/raw/fake_job_postings.csv
Sortie  : data/processed/cvs.jsonl, data/processed/offres.jsonl  (nettoyés, en anglais)
Usage   : python scripts/select_data.py
"""

import re
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from talentmatch.config import PROCESSED_DIR, RAW_DIR  # noqa: E402

SEED = 42

# Majorité de profils IT (cœur du projet) + d'autres métiers pour que le classement ait du contraste.
CV_QUOTAS = {
    "INFORMATION-TECHNOLOGY": 16,
    "ENGINEERING": 4,
    "DESIGNER": 3,
    "HR": 3,
    "FINANCE": 2,
    "SALES": 2,
}

OFFER_QUOTAS = {
    "Information Technology": 50,
    "Engineering": 30,
    "Marketing": 15,
    "Design": 10,
    "Sales": 10,
    "Customer Service": 10,
    "Finance": 5,
    "Accounting/Auditing": 5,
    "Human Resources": 10,
    "Data Analyst": 5,
}


def clean(text: str) -> str:
    if not isinstance(text, str):
        return ""
    text = text.replace("\xa0", " ")
    text = re.sub(r"#(URL|EMAIL|PHONE)_[0-9a-f]+#", "", text)  # jetons d'anonymisation Kaggle
    text = re.sub(r"[ \t]{2,}", "  ", text)
    return text.strip()


def select_cvs() -> pd.DataFrame:
    df = pd.read_csv(RAW_DIR / "Resume.csv")
    df["text"] = df["Resume_str"].map(clean)
    df["n"] = df["text"].str.len()
    df = df[(df.n > 2500) & (df.n < 7000)]  # CV ni vides ni trop longs (coût de traduction)
    parts = [
        df[df.Category == cat].sample(min(k, (df.Category == cat).sum()), random_state=SEED)
        for cat, k in CV_QUOTAS.items()
    ]
    out = pd.concat(parts)
    out = out.rename(columns={"ID": "source_id", "Category": "category"})
    out["id"] = [f"CV{i:03d}" for i in range(1, len(out) + 1)]
    return out[["id", "source_id", "category", "text"]]


def select_offers() -> pd.DataFrame:
    df = pd.read_csv(RAW_DIR / "fake_job_postings.csv")
    df = df[df.fraudulent == 0]  # on ne garde que les vraies offres
    for col in ["title", "company_profile", "description", "requirements"]:
        df[col] = df[col].map(clean)
    df = df[(df.description.str.len() > 300) & (df.requirements.str.len() > 150)]
    df = df.drop_duplicates(subset=["title", "description"])
    parts = [
        df[df.function == fn].sample(min(k, (df.function == fn).sum()), random_state=SEED)
        for fn, k in OFFER_QUOTAS.items()
    ]
    out = pd.concat(parts)
    # Kaggle a supprimé les retours à la ligne : « application.Essential » → « application. Essential »
    for col in ["company_profile", "description", "requirements"]:
        out[col] = out[col].str.replace(r"([.:!?])([A-Z])", r"\1 \2", regex=True)
    out["company_profile"] = out["company_profile"].str.slice(0, 400)
    out["description"] = out["description"].str.slice(0, 1800)
    out["requirements"] = out["requirements"].str.slice(0, 1200)
    out = out.rename(columns={"job_id": "source_id"})
    out["id"] = [f"OF{i:03d}" for i in range(1, len(out) + 1)]
    cols = ["id", "source_id", "title", "location", "function", "industry", "employment_type",
            "required_experience", "required_education", "company_profile", "description", "requirements"]
    return out[cols].fillna("")


def main() -> None:
    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    cvs, offers = select_cvs(), select_offers()
    cvs.to_json(PROCESSED_DIR / "cvs.jsonl", orient="records", lines=True, force_ascii=False)
    offers.to_json(PROCESSED_DIR / "offres.jsonl", orient="records", lines=True, force_ascii=False)
    print(f"{len(cvs)} CV :", cvs.category.value_counts().to_dict())
    print(f"{len(offers)} offres :", offers.function.value_counts().to_dict())


if __name__ == "__main__":
    main()
