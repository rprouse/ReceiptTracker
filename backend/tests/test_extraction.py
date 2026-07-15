from datetime import date
from app.extraction import parse_vlm_json
from app.categories import CATEGORIES


def test_parses_clean_json():
    f = parse_vlm_json('{"date":"2025-12-14","amount":42.5,'
                       '"category":"Utilities","description":"Gas bill"}', CATEGORIES)
    assert f.date == date(2025, 12, 14)
    assert f.amount == 42.5
    assert f.category == "Utilities"
    assert f.description == "Gas bill"

def test_extracts_json_from_code_fence():
    f = parse_vlm_json('```json\n{"amount": 9.99}\n```', CATEGORIES)
    assert f.amount == 9.99
    assert f.date is None

def test_unknown_category_becomes_none():
    f = parse_vlm_json('{"category":"Snacks"}', CATEGORIES)
    assert f.category is None

def test_garbage_returns_all_none():
    f = parse_vlm_json("the receipt total is unclear", CATEGORIES)
    assert f.model_dump() == {"date": None, "amount": None, "category": None, "description": None}

def test_bad_date_is_ignored():
    f = parse_vlm_json('{"date":"Dec 14 2025","amount":1}', CATEGORIES)
    assert f.date is None
    assert f.amount == 1.0
