from datetime import date
from pathlib import Path
from app.naming import slugify, build_filename, unique_filename, final_relative_path


def test_slugify_basic():
    assert slugify("Home Depot — furnace filter!") == "home-depot-furnace-filter"

def test_slugify_ascii_folds_and_truncates():
    assert slugify("Café Réno") == "cafe-reno"
    assert len(slugify("word " * 50, max_len=40)) <= 40
    assert not slugify("x " * 40, max_len=40).endswith("-")

def test_slugify_empty_fallback():
    assert slugify("!!!") == "receipt"

def test_build_filename():
    assert build_filename(date(2025, 12, 14), "Furnace filter") == "2025-12-14-furnace-filter.jpg"

def test_unique_filename_no_collision():
    assert unique_filename("a.jpg", lambda n: False) == "a.jpg"

def test_unique_filename_with_collisions():
    taken = {"a.jpg", "a-2.jpg"}
    assert unique_filename("a.jpg", lambda n: n in taken) == "a-3.jpg"

def test_final_relative_path():
    p = final_relative_path("burma-rd", date(2025, 12, 14), "2025-12-14-x.jpg")
    assert p == Path("burma-rd") / "2025-12" / "2025-12-14-x.jpg"
