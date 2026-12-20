"""Schémas Pydantic : la structure que le LLM doit remplir (sortie structurée, module 1)."""

from typing import Literal

from pydantic import BaseModel, Field


# ─── CV ─────────────────────────────────────────────────────────────
class PersonalInfo(BaseModel):
    """Données personnelles : extraites à part pour pouvoir les retirer avant la notation."""

    name: str | None = None
    email: str | None = None
    phone: str | None = None
    location: str | None = None
    birth_year: int | None = None


class Experience(BaseModel):
    title: str = Field(description="Job title")
    company: str | None = Field(default=None, description="Company name, null if hidden")
    start: str | None = Field(default=None, description="Start date as written, e.g. '07/2014'")
    end: str | None = Field(default=None, description="End date as written, or 'Current'")
    summary: str = Field(description="1-2 sentence summary of the responsibilities and achievements")


class Education(BaseModel):
    degree: str = Field(description="e.g. 'Bachelor of Science', 'MBA', 'High School Diploma'")
    field: str | None = None
    institution: str | None = None
    year: str | None = None


class CVProfile(BaseModel):
    personal: PersonalInfo
    headline: str = Field(description="Main job title or profile headline")
    summary: str = Field(description="2-3 sentence professional summary written from the CV")
    total_years_experience: float | None = Field(
        default=None, description="Estimated total years of professional experience")
    skills: list[str] = Field(description="Technical and professional skills, one per item, deduplicated")
    experiences: list[Experience]
    education: list[Education]
    certifications: list[str] = Field(default_factory=list)
    languages: list[str] = Field(default_factory=list, description="Spoken languages only")


# ─── Offre ──────────────────────────────────────────────────────────
class Criterion(BaseModel):
    name: str = Field(description="Short criterion name, e.g. 'Java', '3+ years backend', 'BSc Computer Science'")
    category: Literal["skill", "experience", "education", "language", "soft_skill", "other"]
    importance: Literal["must_have", "nice_to_have"]
    weight: int = Field(ge=1, le=5, description="1 = minor, 5 = critical")
    description: str = Field(description="What exactly is expected, in one sentence")


class OfferCriteria(BaseModel):
    title: str
    summary: str = Field(description="2 sentence summary of the role")
    min_years_experience: float | None = None
    education_level: str | None = None
    criteria: list[Criterion] = Field(description="5 to 10 evaluation criteria derived from the offer")


# ─── Notation ───────────────────────────────────────────────────────
class CriterionScore(BaseModel):
    criterion: str = Field(description="Exact name of the criterion being scored")
    score: int = Field(ge=0, le=10, description="0 = no evidence at all, 5 = partially met, 10 = fully met")
    evidence: list[str] = Field(
        description="1-3 short quotes copied VERBATIM from the resume that support the score; empty if none")
    justification: str = Field(description="One sentence explaining the score")


class CVEvaluation(BaseModel):
    scores: list[CriterionScore] = Field(description="Exactly one entry per criterion, in the given order")
    strengths: list[str] = Field(description="2-4 main strengths for this role")
    gaps: list[str] = Field(description="Main missing or weak points for this role")
    summary: str = Field(description="2 sentence overall assessment for the recruiter")
    confidence: float = Field(ge=0, le=1, description="Your confidence in this evaluation")


# ─── Préparation des entretiens (mode recruteur) ────────────────────
class EmailDraft(BaseModel):
    subject: str
    body: str = Field(description="Email body. Use the placeholder {candidate_name} for the candidate's name.")


class InterviewPack(BaseModel):
    candidate_id: str
    questions: list[str] = Field(description="5 tailored interview questions, probing the gaps and verifying strengths")
    invitation_email: EmailDraft


class InterviewPlan(BaseModel):
    packs: list[InterviewPack] = Field(description="One pack per shortlisted candidate")


# ─── Mode candidat ──────────────────────────────────────────────────
class OfferGrade(BaseModel):
    offer_id: str
    relevant: bool = Field(description="True if the candidate could realistically apply to this offer")
    reason: str


class OfferGrades(BaseModel):
    grades: list[OfferGrade]


class GapAnalysis(BaseModel):
    offer_id: str
    match_score: int = Field(ge=0, le=100)
    matched: list[str] = Field(description="Requirements of the offer that the candidate already meets")
    missing: list[str] = Field(description="Requirements of the offer that the candidate does not show")
    advice: str = Field(description="One concrete piece of advice to close the main gap")


class GapReport(BaseModel):
    analyses: list[GapAnalysis]


class LetterReview(BaseModel):
    approved: bool = Field(description="True only if the letter has no invented facts and follows all rules")
    issues: list[str] = Field(description="Concrete problems to fix; empty if approved")
