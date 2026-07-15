import json
import httpx
from datetime import date
from app.extraction import parse_vlm_json, OpenAICompatExtractor, NullExtractor
from app.categories import CATEGORIES


def _transport(handler):
    return httpx.MockTransport(handler)


async def test_extractor_returns_parsed_fields():
    def handler(request: httpx.Request) -> httpx.Response:
        payload = {"choices": [{"message": {"content":
            json.dumps({"amount": 12.34, "category": "Travel", "description": "Taxi"})}}]}
        return httpx.Response(200, json=payload)
    client = httpx.AsyncClient(transport=_transport(handler), base_url="http://vlm")
    ex = OpenAICompatExtractor("http://vlm/v1", "m", None, 5.0, CATEGORIES, client=client)
    f = await ex.extract(b"\xff\xd8jpeg")
    assert f.amount == 12.34 and f.category == "Travel" and f.description == "Taxi"


async def test_extractor_timeout_returns_empty():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.TimeoutException("slow")
    client = httpx.AsyncClient(transport=_transport(handler), base_url="http://vlm")
    ex = OpenAICompatExtractor("http://vlm/v1", "m", None, 0.01, CATEGORIES, client=client)
    f = await ex.extract(b"x")
    assert f.model_dump() == {"date": None, "amount": None, "category": None, "description": None}


async def test_extractor_http_error_returns_empty():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="boom")
    client = httpx.AsyncClient(transport=_transport(handler), base_url="http://vlm")
    ex = OpenAICompatExtractor("http://vlm/v1", "m", None, 5.0, CATEGORIES, client=client)
    f = await ex.extract(b"x")
    assert f.amount is None


async def test_null_extractor():
    f = await NullExtractor().extract(b"x")
    assert f.amount is None


def test_boolean_amount_is_rejected():
    f = parse_vlm_json('{"amount": true}', CATEGORIES)
    assert f.amount is None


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
