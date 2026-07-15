import copy
import re
from datetime import date

import pytest

from app.sheets import (
    HEADER, SheetsError, tab_name_for_date, first_empty_data_row,
    get_or_create_year_worksheet, write_row, SheetsAppender,
)


class FakeWorksheet:
    def __init__(self, title, rows=None):
        self.title = title
        self.cells: dict[int, list] = {}          # 1-indexed row -> list of cell values
        self.cleared: list[str] = []
        self._parent = None
        if rows:
            for idx, r in enumerate(rows, start=1):
                self.cells[idx] = list(r)

    def col_values(self, col):                     # gspread: values up to last non-empty, 1-indexed col
        if not self.cells:
            return []
        out = []
        for r in range(1, max(self.cells) + 1):
            row = self.cells.get(r, [])
            out.append(row[col - 1] if len(row) >= col else "")
        while out and (out[-1] is None or out[-1] == ""):
            out.pop()
        return out

    def update(self, values, range_name=None, value_input_option=None):
        m = re.match(r"[A-Z]+(\d+):[A-Z]+\d+", range_name)
        self.cells[int(m.group(1))] = list(values[0])

    def batch_clear(self, ranges):                 # values only; header (row 1) survives
        self.cleared.extend(ranges)
        for r in list(self.cells):
            if r >= 2:
                del self.cells[r]

    def duplicate(self, insert_sheet_index=None, new_sheet_id=None, new_sheet_name=None):
        return self._parent._register_duplicate(self, new_sheet_name)


class FakeSpreadsheet:
    def __init__(self, tabs):
        self._ws = dict(tabs)
        for ws in self._ws.values():
            ws._parent = self

    def worksheets(self):
        return list(self._ws.values())

    def _register_duplicate(self, template, new_name):
        ws = FakeWorksheet(new_name)
        ws.cells = copy.deepcopy(template.cells)
        ws._parent = self
        self._ws[new_name] = ws
        return ws


class FakeClient:
    def __init__(self, ss):
        self.ss = ss

    def open_by_key(self, _id):
        return self.ss


def _row(d="2025-12-14"):
    return [d, 42.5, "Utilities", "Gas", "2025-12-14-gas.jpg", "2026-01-02T09:00:00-07:00"]


def test_tab_name_uses_year():
    assert tab_name_for_date(date(2025, 12, 14)) == "2025"

def test_first_empty_row_on_header_only_tab_is_2():
    ws = FakeWorksheet("2025", rows=[HEADER])
    assert first_empty_data_row(ws) == 2

def test_first_empty_row_after_existing_data():
    ws = FakeWorksheet("2025", rows=[HEADER, _row("2025-01-01"), _row("2025-01-02")])
    assert first_empty_data_row(ws) == 4

def test_first_empty_row_finds_gap_in_date_column():
    ws = FakeWorksheet("2025", rows=[HEADER, _row("2025-01-01"),
                                     ["", "", "", "", "", ""], _row("2025-01-03")])
    assert first_empty_data_row(ws) == 3

def test_write_row_updates_A_to_F():
    ws = FakeWorksheet("2025", rows=[HEADER])
    write_row(ws, 2, _row())
    assert ws.cells[2] == _row()

def test_get_or_create_returns_existing_year_tab():
    existing = FakeWorksheet("2025", rows=[HEADER])
    ss = FakeSpreadsheet({"2025": existing})
    assert get_or_create_year_worksheet(ss, "2025") is existing

def test_get_or_create_duplicates_latest_and_clears_data():
    ss = FakeSpreadsheet({
        "2024": FakeWorksheet("2024", rows=[HEADER, _row("2024-05-01")]),
        "2025": FakeWorksheet("2025", rows=[HEADER, _row("2025-05-01")]),
    })
    new = get_or_create_year_worksheet(ss, "2026")
    assert new.title == "2026"
    assert new.cells[1] == HEADER            # header carried over from the duplicate
    assert list(new.cells) == [1]            # data rows cleared
    assert "A2:F" in new.cleared             # values-only clear preserves the dropdown

def test_get_or_create_raises_without_a_year_tab_to_copy():
    ss = FakeSpreadsheet({"Summary": FakeWorksheet("Summary", rows=[["stuff"]])})
    with pytest.raises(SheetsError):
        get_or_create_year_worksheet(ss, "2026")

def test_append_receipt_writes_first_empty_row():
    ws = FakeWorksheet("2025", rows=[HEADER, _row("2025-01-01")])
    appender = SheetsAppender(FakeClient(FakeSpreadsheet({"2025": ws})))
    appender.append_receipt("SID", date(2025, 12, 14), _row())
    assert ws.cells[3] == _row()             # written into row 3 (first empty)

def test_december_receipt_entered_in_january_uses_prior_year_tab():
    ws = FakeWorksheet("2025", rows=[HEADER])
    appender = SheetsAppender(FakeClient(FakeSpreadsheet({"2025": ws})))
    appender.append_receipt("SID", date(2025, 12, 31), _row("2025-12-31"))
    assert ws.cells[2][0] == "2025-12-31"
