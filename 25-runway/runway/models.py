from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import List, Optional


@dataclass
class Invoice:
    """An invoice you sent a client. Amounts are in the invoice's own currency until converted."""
    client: str
    number: str
    issued: Optional[date]
    due: Optional[date]
    amount: float
    outstanding: float  # still unpaid
    paid_on: Optional[date] = None
    currency: str = ""
    email: str = ""
    contact: str = ""
    url: str = ""
    memo: str = ""
    reminders_sent: int = 0
    source: str = ""

    @property
    def is_open(self) -> bool:
        return self.outstanding > 0.005


@dataclass
class Expense:
    """A cost going out: recurring (payroll, rent, software) or one-off (a bill with a due date)."""
    name: str
    amount: float
    frequency: str  # weekly, biweekly, semimonthly, monthly, quarterly, annually, once
    next_date: date
    category: str = "other"  # payroll, rent, software, contractors, tax, bill, other
    end_date: Optional[date] = None
    source: str = ""


@dataclass
class Scheduled:
    """Money you expect to invoice: a retainer or a milestone that isn't invoiced yet."""
    client: str
    amount: float
    frequency: str  # monthly, quarterly, once
    invoice_date: date
    terms_days: Optional[int] = None
    end_date: Optional[date] = None
    description: str = ""
    currency: str = ""


@dataclass
class Deal:
    """A pipeline deal: in each simulated future it closes or not with its probability."""
    name: str
    client: str
    amount: float
    close_date: Optional[date]
    probability: float
    stage: str = ""
    currency: str = ""
    source: str = ""


@dataclass
class Contact:
    client: str
    name: str = ""
    email: str = ""
    terms_days: Optional[int] = None


class Notes:
    """Collects plain-English warnings about missing or messy input for the report."""

    def __init__(self) -> None:
        self.items: List[str] = []

    def add(self, text: str) -> None:
        if text not in self.items:
            self.items.append(text)
