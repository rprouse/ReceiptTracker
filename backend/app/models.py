import datetime
from pydantic import BaseModel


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
