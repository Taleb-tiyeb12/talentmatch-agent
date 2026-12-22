"""Critères modifiés par le recruteur."""

import pytest
from conftest import criterion

from talentmatch.criteria import MAX_CRITERIA, clean_criteria, edit_mode


def test_clean_trims_and_fills_the_description():
    c = criterion("  Active   Directory ")
    c.description = " "
    cleaned = clean_criteria([c])[0]
    assert (cleaned.name, cleaned.description) == ("Active Directory", "Active Directory")


@pytest.mark.parametrize("criteria", [
    [], [criterion(f"C{i}") for i in range(MAX_CRITERIA + 1)], [criterion("  ")],
    [criterion("Java"), criterion("java ")], [criterion("x" * 81)], [criterion("Java", description="x" * 301)]])
def test_clean_rejects_invalid_lists(criteria):
    with pytest.raises(ValueError):
        clean_criteria(criteria)


@pytest.mark.parametrize("name", ["Age under 30", "Âge", "Gender: male", "Nationalité française", "No pregnancy, marital status"])
def test_protected_characteristics_are_refused(name):
    with pytest.raises(ValueError, match="discriminant"):
        clean_criteria([criterion(name)])


@pytest.mark.parametrize("name", ["Project management", "English language", "Cloud storage", "Agent-based design"])
def test_ordinary_criteria_are_accepted(name):
    assert clean_criteria([criterion(name)])


def test_edit_mode(offer):
    def edited(change):
        o = offer.model_copy(deep=True)
        change(o.criteria)
        return edit_mode(offer, o)
    assert edited(lambda c: None) == "none"
    assert edited(lambda c: setattr(c[0], "weight", 1)) == "weights"
    assert edited(lambda c: setattr(c[0], "importance", "nice_to_have")) == "weights"
    assert edited(lambda c: c.pop()) == "weights"
    assert edited(lambda c: c.append(criterion("Linux"))) == "full"
    assert edited(lambda c: setattr(c[0], "description", "Something else")) == "full"
