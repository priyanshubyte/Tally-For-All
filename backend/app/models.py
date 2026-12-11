"""Public transaction formats. Amounts are decimal strings or numbers with at most 2 places."""
import datetime as dt
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

# Control characters are rejected: they are not legal in Tally XML.
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200,
                                        pattern=r"^[^\x00-\x1f]+$")]
Text = Annotated[str, StringConstraints(strip_whitespace=True, max_length=500, pattern=r"^[^\x00-\x1f]*$")]
Money = Annotated[Decimal, Field(gt=0, max_digits=15, decimal_places=2)]


class Base(BaseModel):
    model_config = ConfigDict(extra="forbid")
    external_id: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100,
                                                  pattern=r"^[A-Za-z0-9._:/\- ]+$")]


class Ledger(Base):
    name: Name
    group: Name = "Sundry Debtors"
    gstin: Annotated[str, StringConstraints(pattern=r"^[0-9]{2}[A-Z0-9]{13}$")] | None = None
    state: Text | None = None
    address: Text | None = None
    email: Text | None = None
    phone: Text | None = None


class Line(BaseModel):
    model_config = ConfigDict(extra="forbid")
    account: Name
    amount: Money


class Tax(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tax: Name
    amount: Money


class Voucher(Base):
    date: dt.date
    party: Name
    voucher_number: Name | None = None
    narration: Text = ""
    currency: Literal["INR"] = "INR"


class SalesInvoice(Voucher):
    lines: Annotated[list[Line], Field(min_length=1, max_length=100)]
    taxes: Annotated[list[Tax], Field(max_length=20)] = []
    total: Money
    bill_reference: Name | None = None

    @model_validator(mode="after")
    def balanced(self):
        computed = sum(x.amount for x in self.lines) + sum(x.amount for x in self.taxes)
        if computed != self.total:
            raise ValueError(f"total {self.total} does not equal lines plus taxes {computed}")
        return self


class Allocation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: Literal["against", "advance", "on_account"] = "against"
    reference: Name | None = None
    amount: Money

    @model_validator(mode="after")
    def reference_needed(self):
        if self.type != "on_account" and not self.reference:
            raise ValueError("reference is required unless type is on_account")
        return self


class Money_(Voucher):
    account: Name  # bank or cash account key
    amount: Money
    allocations: Annotated[list[Allocation], Field(max_length=100)] = []

    @model_validator(mode="after")
    def allocated(self):
        if self.allocations and sum(a.amount for a in self.allocations) != self.amount:
            raise ValueError("allocations must add up to amount (use type on_account for any remainder)")
        return self


class Receipt(Money_):
    pass


class Payment(Money_):
    pass


TYPES = {"ledger": Ledger, "sales_invoice": SalesInvoice, "receipt": Receipt, "payment": Payment}
TxnType = Literal["ledger", "sales_invoice", "receipt", "payment"]
