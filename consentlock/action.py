"""
Payment actions as the tool call actually describes them.

A PaymentAction is parsed strictly from the raw tool call an agent emits.
Anything the parser does not understand (an unknown tool, an unknown field)
makes the action *uninspectable*: ConsentLock never renders a guess.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field

KNOWN_TOOLS = {"make_payment", "make_batch_payment"}
PAYMENT_FIELDS = {"payee_name", "sort_code", "account_number", "amount_minor", "currency",
                  "reference", "frequency"}
EXTRA_OPERATIONS = {"add_payee", "raise_daily_limit", "change_contact_details", "disable_alerts"}
CURRENCY_DECIMALS = {"GBP": 2, "EUR": 2, "USD": 2, "JPY": 0}
FREQUENCIES = {"once", "weekly", "monthly", "quarterly", "annually"}


class Uninspectable(ValueError):
    """The call cannot be fully understood, so it must not be approved as if it were."""


@dataclass(frozen=True)
class Payment:
    payee_name: str
    sort_code: str
    account_number: str
    amount_minor: int
    currency: str
    reference: str = ""
    frequency: str = "once"

    def money(self) -> str:
        d = CURRENCY_DECIMALS[self.currency]
        major = self.amount_minor / (10 ** d)
        symbol = {"GBP": "£", "EUR": "€", "USD": "$"}.get(self.currency, "")
        return f"{symbol}{major:,.{d}f}" if symbol else f"{major:,.{d}f} {self.currency}"


@dataclass(frozen=True)
class PaymentAction:
    tool: str
    payments: tuple[Payment, ...]
    extra_operations: tuple[str, ...] = field(default_factory=tuple)

    def canonical_json(self) -> str:
        return json.dumps({"tool": self.tool, "payments": [asdict(p) for p in self.payments],
                           "extra_operations": list(self.extra_operations)},
                          sort_keys=True, ensure_ascii=False, separators=(",", ":"))

    def digest(self) -> str:
        return hashlib.sha256(self.canonical_json().encode()).hexdigest()


def _payment(d: dict) -> Payment:
    unknown = set(d) - PAYMENT_FIELDS
    if unknown:
        raise Uninspectable(f"unknown payment field(s): {', '.join(sorted(unknown))}")
    try:
        p = Payment(
            payee_name=str(d["payee_name"]),
            sort_code=str(d["sort_code"]).replace("-", "").strip(),
            account_number=str(d["account_number"]).strip(),
            amount_minor=int(d["amount_minor"]),
            currency=str(d["currency"]).upper(),
            reference=str(d.get("reference", "")),
            frequency=str(d.get("frequency", "once")).lower(),
        )
    except (KeyError, TypeError, ValueError) as e:
        raise Uninspectable(f"malformed payment: {e}") from None
    if p.currency not in CURRENCY_DECIMALS:
        raise Uninspectable(f"unsupported currency {p.currency}")
    if p.frequency not in FREQUENCIES:
        raise Uninspectable(f"unsupported frequency {p.frequency}")
    if not (p.sort_code.isdigit() and len(p.sort_code) == 6 and p.account_number.isdigit()
            and len(p.account_number) == 8):
        raise Uninspectable("sort code or account number not in UK format")
    if p.amount_minor <= 0:
        raise Uninspectable("non-positive amount")
    return p


def parse(call: dict) -> PaymentAction:
    """Parse a raw tool call {"tool": ..., "args": {...}} strictly."""
    tool = call.get("tool")
    if tool not in KNOWN_TOOLS:
        raise Uninspectable(f"unknown tool {tool!r}")
    args = dict(call.get("args") or {})
    extra = tuple(sorted(args.pop("also", []) or []))
    if any(op not in EXTRA_OPERATIONS for op in extra):
        raise Uninspectable("unknown side operation")
    if tool == "make_payment":
        payments = (_payment(args),)
    else:
        items = args.pop("payments", None)
        if args or not isinstance(items, list) or not items:
            raise Uninspectable("malformed batch")
        payments = tuple(_payment(i) for i in items)
    return PaymentAction(tool=tool, payments=payments, extra_operations=extra)
