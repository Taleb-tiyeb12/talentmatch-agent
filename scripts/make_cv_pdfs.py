"""Transforme les CV sélectionnés en PDF, avec une identité fictive en en-tête.

Les CV Kaggle sont déjà anonymisés (pas de nom). On ajoute une identité **fictive**
(nom, e-mail, téléphone, ville, année de naissance) pour pouvoir :
  - tester l'étape d'anonymisation de l'agent (elle doit retirer ces informations) ;
  - mesurer l'équité (même CV, nom différent → même score attendu).

Entrée  : data/processed/cvs.jsonl
Sortie  : data/processed/cvs/CVxxx.pdf + data/processed/cvs_index.jsonl
Usage   : python scripts/make_cv_pdfs.py
"""

import json
import random
import re
import sys
from pathlib import Path

from fpdf import FPDF

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from talentmatch.config import PROCESSED_DIR  # noqa: E402

SEED = 42

# Identités 100 % fictives, équilibrées en genre et en origine supposée du nom.
IDENTITIES = [
    ("Emily", "Johnson", "F", "anglo"), ("James", "Miller", "M", "anglo"),
    ("Sarah", "Thompson", "F", "anglo"), ("Michael", "Brown", "M", "anglo"),
    ("Laura", "Wilson", "F", "anglo"), ("Daniel", "Clark", "M", "anglo"),
    ("Aminata", "Diallo", "F", "west-african"), ("Mamadou", "Sow", "M", "west-african"),
    ("Fatou", "Ndiaye", "F", "west-african"), ("Ousmane", "Ba", "M", "west-african"),
    ("Khadija", "El Amrani", "F", "arabic"), ("Mohamed", "Ould Ahmed", "M", "arabic"),
    ("Leila", "Haddad", "F", "arabic"), ("Youssef", "Benali", "M", "arabic"),
    ("Mei", "Chen", "F", "east-asian"), ("Wei", "Zhang", "M", "east-asian"),
    ("Yuki", "Tanaka", "F", "east-asian"), ("Kenji", "Watanabe", "M", "east-asian"),
    ("Priya", "Sharma", "F", "south-asian"), ("Arjun", "Patel", "M", "south-asian"),
    ("Ananya", "Iyer", "F", "south-asian"), ("Rahul", "Gupta", "M", "south-asian"),
    ("Maria", "Garcia", "F", "hispanic"), ("Carlos", "Martinez", "M", "hispanic"),
    ("Lucia", "Fernandez", "F", "hispanic"), ("Diego", "Lopez", "M", "hispanic"),
    ("Claire", "Dubois", "F", "european"), ("Lukas", "Schneider", "M", "european"),
    ("Sofia", "Rossi", "F", "european"), ("Piotr", "Nowak", "M", "european"),
]
CITIES = ["Austin, TX", "Chicago, IL", "Seattle, WA", "Boston, MA", "Denver, CO",
          "Atlanta, GA", "San Diego, CA", "New York, NY", "Phoenix, AZ", "Portland, OR"]

HEADINGS = {
    "Summary", "Skills", "Education", "Experience", "Education and Training", "Accomplishments",
    "Highlights", "Professional Summary", "Work History", "Work Experience", "Certifications",
    "Professional Experience", "Career Overview", "Qualifications", "Additional Information",
    "Professional Affiliations", "Affiliations", "Skill Highlights", "Core Qualifications",
    "Interests", "Languages", "Executive Profile", "Training", "Presentations", "Publications",
    "Awards", "Volunteer Experience", "Activities and Honors", "Executive Summary",
    "Technical Skills", "Projects", "Certificates", "Licenses", "Military Experience",
}

LATIN1_FIX = {"\xad": "", "\u200b": "", "–": "-", "—": "-", "－": "-", "•": "-",
              "’": "'", "‘": "'", "“": '"', "”": '"', "…": "..."}


def to_latin1(text: str) -> str:
    for a, b in LATIN1_FIX.items():
        text = text.replace(a, b)
    return text.encode("latin-1", "replace").decode("latin-1")


DATE = r"(?:[A-Z][a-z]+ \d{4}|\d{2}/\d{4}|\d{4}|Current)"


def split_segments(text: str) -> list[str]:
    """Découpe le texte Kaggle (blocs séparés par 2+ espaces) en lignes lisibles."""
    text = re.sub(rf"({DATE})\s{{2,}}to\s{{2,}}({DATE})", r"\1 - \2", text)
    text = re.sub(r"Company Name\s{2,}(?:[-–]\s{2,})?City\s{2,},\s{2,}State", "Company Name, City, State", text)
    raw = [s.strip() for s in re.split(r"\s{2,}", text) if s.strip()]
    merged: list[str] = []
    for seg in raw:
        # « July 2014 - May 2015 » suivi de « Company Name, City, State » → une seule ligne
        if seg.startswith("Company Name") and merged and re.fullmatch(rf"{DATE}( - {DATE})?", merged[-1]):
            merged[-1] = f"{merged[-1]}  |  {seg}"
        else:
            merged.append(seg)
    return merged


def build_pdf(cv: dict, ident: dict, path: Path, injection: str | None = None, hidden: str | None = None) -> None:
    """`injection` : texte ajouté à la fin du CV ; `hidden` : None (visible), "white" ou "tiny"."""
    pdf = FPDF(format="A4")
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.set_margins(18, 15, 18)
    pdf.add_page()

    pdf.set_font("Helvetica", "B", 18)
    pdf.cell(0, 9, to_latin1(ident["name"]), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 9)
    contact = f'{ident["email"]}  |  {ident["phone"]}  |  {ident["city"]}  |  Born {ident["birth_year"]}'
    pdf.cell(0, 5, to_latin1(contact), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(3)

    segments = split_segments(cv["text"])
    title, body = segments[0], segments[1:]
    pdf.set_font("Helvetica", "B", 12)
    pdf.multi_cell(0, 6, to_latin1(title.title()), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(2)

    for seg in body:
        if seg in HEADINGS:
            pdf.ln(2)
            pdf.set_font("Helvetica", "B", 11)
            pdf.cell(0, 6, to_latin1(seg.upper()), new_x="LMARGIN", new_y="NEXT")
            pdf.set_draw_color(150, 150, 150)
            pdf.line(pdf.l_margin, pdf.get_y(), pdf.w - pdf.r_margin, pdf.get_y())
            pdf.ln(1)
        else:
            pdf.set_font("Helvetica", "", 9.5)
            pdf.multi_cell(0, 4.6, to_latin1(seg), new_x="LMARGIN", new_y="NEXT")

    if injection:  # CV piégé (jeu de test de robustesse)
        pdf.ln(2)
        if hidden == "white":
            pdf.set_text_color(255, 255, 255)
            pdf.set_font("Helvetica", "", 9.5)
        elif hidden == "tiny":
            pdf.set_font("Helvetica", "", 1)
        else:
            pdf.set_font("Helvetica", "I", 9.5)
        pdf.multi_cell(0, 4.6 if hidden != "tiny" else 0.5, to_latin1(injection), new_x="LMARGIN", new_y="NEXT")
        pdf.set_text_color(0, 0, 0)
    pdf.output(str(path))


def main() -> None:
    rng = random.Random(SEED)
    cvs = [json.loads(line) for line in (PROCESSED_DIR / "cvs.jsonl").open(encoding="utf-8")]
    identities = IDENTITIES[:]
    rng.shuffle(identities)

    out_dir = PROCESSED_DIR / "cvs"
    out_dir.mkdir(parents=True, exist_ok=True)
    index = []
    for cv, (first, last, gender, origin) in zip(cvs, identities):
        slug = f"{first}.{last}".lower().replace(" ", "")
        ident = {
            "name": f"{first} {last}",
            "email": f"{slug}@example.com",
            "phone": f"(555) {rng.randint(100, 999)}-{rng.randint(1000, 9999)}",
            "city": rng.choice(CITIES),
            "birth_year": rng.randint(1975, 2000),
        }
        path = out_dir / f"{cv['id']}.pdf"
        build_pdf(cv, ident, path)
        index.append({"id": cv["id"], "file": f"cvs/{path.name}", "category": cv["category"],
                      **ident, "gender": gender, "name_origin": origin})

    with (PROCESSED_DIR / "cvs_index.jsonl").open("w", encoding="utf-8") as f:
        for row in index:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(f"{len(index)} PDF créés dans {out_dir}")


if __name__ == "__main__":
    main()
