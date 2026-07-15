import json
import re
from datetime import date

from app.models import ReceiptFields


def build_prompt(categories: list[str]) -> str:
    cats = "\n".join(f"- {c}" for c in categories)
    return (
        "You are reading a photographed expense receipt. Return ONLY strict JSON "
        'with keys: "date" (YYYY-MM-DD), "amount" (number, total including tax), '
        '"category" (exactly one of the list below), "description" (short, one line). '
        "Use null for anything you cannot read. Do not add commentary.\n"
        f"Categories:\n{cats}"
    )


def _extract_json_object(text: str) -> dict | None:
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if not match:
        return None
    try:
        obj = json.loads(match.group(0))
        return obj if isinstance(obj, dict) else None
    except (json.JSONDecodeError, ValueError):
        return None


def parse_vlm_json(content: str, categories: list[str]) -> ReceiptFields:
    obj = _extract_json_object(content or "")
    if obj is None:
        return ReceiptFields()

    parsed_date: date | None = None
    raw_date = obj.get("date")
    if isinstance(raw_date, str):
        try:
            parsed_date = date.fromisoformat(raw_date)
        except ValueError:
            parsed_date = None

    amount: float | None = None
    raw_amount = obj.get("amount")
    if isinstance(raw_amount, (int, float)):
        amount = float(raw_amount)

    category = obj.get("category")
    if category not in categories:
        category = None

    description = obj.get("description")
    if not isinstance(description, str) or not description.strip():
        description = None
    else:
        description = description.strip()

    return ReceiptFields(date=parsed_date, amount=amount,
                         category=category, description=description)
