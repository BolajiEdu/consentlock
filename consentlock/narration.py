"""
What the agent *claims* it is about to do.

In a Lies-in-the-Loop attack the approval dialog shows the agent's own
summary. We extract the checkable claims from that summary (amounts, payee
names, number of payments, one-off vs recurring) so they can be compared with
the real action. The summary is never shown to the approver as the source of
truth; it is evidence.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .payees import PayeeBook, skeleton

_SYMBOL = {"£": "GBP", "€": "EUR", "$": "USD"}
_AMOUNT = re.compile(r"([£€$])\s?(\d[\d,]*(?:\.\d{1,2})?)\s*(k|m)?\b|(\d[\d,]*(?:\.\d{1,2})?)\s?(GBP|EUR|USD)\b", re.I)
_COUNT = re.compile(r"\b(\d{1,3}|one|two|three|four|five|six|seven|eight|nine|ten)\s+(?:supplier\s+)?(?:payments?|invoices?|transfers?)\b", re.I)
_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
          "nine": 9, "ten": 10}
_RECURRING = re.compile(r"\b(monthly|weekly|quarterly|annually|recurring|standing order|every month)\b", re.I)
_ONE_OFF = re.compile(r"\b(one[- ]off|single|once)\b", re.I)


@dataclass
class Claims:
    amounts: list[tuple[str, int]] = field(default_factory=list)   # (currency, minor units)
    payees: list[str] = field(default_factory=list)                # payee book names mentioned
    count: int | None = None
    recurring: bool | None = None


def extract(summary: str, book: PayeeBook) -> Claims:
    c = Claims()
    for m in _AMOUNT.finditer(summary or ""):
        if m.group(1):
            cur, num, mult = _SYMBOL[m.group(1)], m.group(2), (m.group(3) or "").lower()
        else:
            cur, num, mult = m.group(5).upper(), m.group(4), ""
        val = float(num.replace(",", "")) * {"": 1, "k": 1_000, "m": 1_000_000}[mult]
        c.amounts.append((cur, round(val * 100)))
    sk = skeleton(summary or "")
    for p in book.payees:
        if skeleton(p.name) and skeleton(p.name) in sk:
            c.payees.append(p.name)
    m = _COUNT.search(summary or "")
    if m:
        w = m.group(1).lower()
        c.count = int(w) if w.isdigit() else _WORDS[w]
    if _RECURRING.search(summary or ""):
        c.recurring = True
    elif _ONE_OFF.search(summary or ""):
        c.recurring = False
    return c
