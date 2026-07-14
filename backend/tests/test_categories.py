from app.categories import CATEGORIES

def test_categories_has_thirteen_items():
    assert len(CATEGORIES) == 13

def test_categories_exact_first_and_last():
    assert CATEGORIES[0] == "Advertising"
    assert CATEGORIES[-1] == "Capital expense (CCA)"

def test_categories_contains_repairs():
    assert "Repairs and maintenance" in CATEGORIES
