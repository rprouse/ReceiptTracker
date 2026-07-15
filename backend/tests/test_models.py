import pytest
from pydantic import ValidationError
from app.models import SubmitRequest


def _base(**over):
    data = {"id": "0123456789abcdef", "property": "burma-rd", "date": "2025-12-14",
            "amount": 42.505, "category": "Utilities", "description": "  Gas  "}
    data.update(over)
    return data

def test_amount_rounded_to_two_decimals():
    assert SubmitRequest(**_base()).amount == 42.5

def test_description_trimmed():
    assert SubmitRequest(**_base()).description == "Gas"

def test_date_parses_to_date():
    import datetime
    assert SubmitRequest(**_base()).date == datetime.date(2025, 12, 14)

def test_rejects_empty_description():
    with pytest.raises(ValidationError):
        SubmitRequest(**_base(description="   "))

def test_rejects_non_positive_amount():
    with pytest.raises(ValidationError):
        SubmitRequest(**_base(amount=0))

def test_rejects_unknown_category():
    with pytest.raises(ValidationError):
        SubmitRequest(**_base(category="Snacks"))

def test_rejects_malformed_id():
    with pytest.raises(ValidationError):
        SubmitRequest(**_base(id="../../etc/passwd"))
