import datetime
import re
from decimal import Decimal
from pydantic import BaseModel, field_validator
from app.categories import CATEGORIES


class ReceiptFields(BaseModel):
    # NOTE: imported as `datetime` (not `from datetime import date`) because the
    # field name below is also `date`. On Python 3.14 (PEP 649 deferred
    # annotations), `date: date | None = None` rebinds the class-body name
    # `date` to the default value `None` before pydantic resolves the string
    # annotation, causing `TypeError: unsupported operand type(s) for |:
    # 'NoneType' and 'NoneType'`. Using the module-qualified name avoids the
    # shadowing; the field name/contract is unchanged.
    date: datetime.date | None = None
    amount: float | None = None
    category: str | None = None
    description: str | None = None


class CaptureResponse(BaseModel):
    id: str
    fields: ReceiptFields


class SubmitRequest(BaseModel):
    id: str
    property: str
    date: datetime.date  # NOTE: datetime.date, not `from datetime import date` (Py 3.14 shadowing)
    amount: float
    category: str
    description: str

    @field_validator("id")
    @classmethod
    def _valid_id(cls, v: str) -> str:
        if not re.fullmatch(r"[0-9a-f]{16}", v):
            raise ValueError("invalid id")
        return v

    @field_validator("amount")
    @classmethod
    def _positive_two_dp(cls, v: float) -> float:
        if v <= 0:
            raise ValueError("amount must be positive")
        # Use Decimal for precise rounding to 2 decimals (avoids float precision issues)
        return float(Decimal(str(v)).quantize(Decimal('0.01')))

    @field_validator("description")
    @classmethod
    def _non_empty(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("description is required")
        return v

    @field_validator("category")
    @classmethod
    def _known_category(cls, v: str) -> str:
        if v not in CATEGORIES:
            raise ValueError("unknown category")
        return v


class SubmitResponse(BaseModel):
    ok: bool
    filename: str
    error: str | None = None
