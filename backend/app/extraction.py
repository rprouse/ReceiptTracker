import base64
import json
import logging
import re
from datetime import date

import httpx

from app.models import ReceiptFields

log = logging.getLogger("receipts.vlm")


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
    if isinstance(raw_amount, (int, float)) and not isinstance(raw_amount, bool):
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


class NullExtractor:
    async def extract(self, image_bytes: bytes) -> ReceiptFields:
        return ReceiptFields()


class OpenAICompatExtractor:
    def __init__(self, endpoint: str, model: str, api_key: str | None,
                 timeout: float, categories: list[str],
                 client: httpx.AsyncClient | None = None):
        self._endpoint = endpoint.rstrip("/")
        self._model = model
        self._api_key = api_key
        self._timeout = timeout
        self._categories = categories
        self._client = client  # injectable for tests

    async def extract(self, image_bytes: bytes) -> ReceiptFields:
        try:
            b64 = base64.b64encode(image_bytes).decode("ascii")
            body = {
                "model": self._model,
                "temperature": 0,
                "messages": [{
                    "role": "user",
                    "content": [
                        {"type": "text", "text": build_prompt(self._categories)},
                        {"type": "image_url",
                         "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
                    ],
                }],
            }
            headers = {"Authorization": f"Bearer {self._api_key}"} if self._api_key else {}
            if self._client is not None:
                resp = await self._client.post(
                    f"{self._endpoint}/chat/completions", json=body,
                    headers=headers, timeout=self._timeout)
            else:
                async with httpx.AsyncClient(timeout=self._timeout) as client:
                    resp = await client.post(
                        f"{self._endpoint}/chat/completions", json=body, headers=headers)
            resp.raise_for_status()
            content = resp.json()["choices"][0]["message"]["content"]
            return parse_vlm_json(content, self._categories)
        except Exception:
            log.warning("VLM extraction failed; returning empty fields", exc_info=True)
            return ReceiptFields()
