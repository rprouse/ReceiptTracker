from datetime import date
from pathlib import Path

from gspread.utils import ValueInputOption

HEADER: list[str] = ["Date", "Amount", "Category", "Description", "Photo filename", "Entered at"]


class SheetsError(RuntimeError):
    """Raised when the sheet cannot satisfy a write (e.g. no year tab to copy)."""


def tab_name_for_date(d: date) -> str:
    return str(d.year)


def first_empty_data_row(worksheet) -> int:
    """First row (>= 2) whose Date cell (column A) is empty. Row 1 is the header."""
    dates = worksheet.col_values(1)  # trimmed at the last non-empty cell
    for i in range(1, len(dates)):   # i == 1 -> row 2
        value = dates[i]
        if value is None or str(value).strip() == "":
            return i + 1
    return len(dates) + 1


def get_or_create_year_worksheet(spreadsheet, year_title: str):
    by_title = {ws.title: ws for ws in spreadsheet.worksheets()}
    if year_title in by_title:
        return by_title[year_title]
    year_tabs = sorted((t for t in by_title if len(t) == 4 and t.isdigit()), key=int)
    if not year_tabs:
        raise SheetsError(f"No existing year tab to duplicate for {year_title!r}")
    template = by_title[year_tabs[-1]]
    new_ws = template.duplicate(new_sheet_name=year_title)
    # Clear values only (not formatting/validation): keeps the header, the summary
    # table to the right, and the Category dropdown on the emptied cells.
    new_ws.batch_clear(["A2:F"])
    return new_ws


def write_row(worksheet, row_index: int, row: list) -> None:
    worksheet.update([row], f"A{row_index}:F{row_index}",
                     value_input_option=ValueInputOption.user_entered)


class SheetsAppender:
    def __init__(self, client):
        self._client = client

    def append_receipt(self, spreadsheet_id: str, receipt_date: date, row: list) -> None:
        spreadsheet = self._client.open_by_key(spreadsheet_id)
        worksheet = get_or_create_year_worksheet(spreadsheet, tab_name_for_date(receipt_date))
        write_row(worksheet, first_empty_data_row(worksheet), row)


def build_client(credentials_path: Path):
    import gspread
    from google.oauth2.service_account import Credentials

    # Sheets are shared explicitly with the service account, so only the
    # spreadsheets scope is needed (no Drive API).
    scopes = ["https://www.googleapis.com/auth/spreadsheets"]
    creds = Credentials.from_service_account_file(str(credentials_path), scopes=scopes)
    return gspread.authorize(creds)
