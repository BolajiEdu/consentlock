"""
Payee knowledge: who the organisation normally pays, and how a name can lie.

Two payment specific checks that a "render the real tool call" approval box
does not give you:

* Confirmation of Payee style matching. The name an agent puts on a payment is
  just a string. What matters is whether that name belongs to the sort code and
  account number the money goes to. We compare against the organisation's own
  payee book and return MATCH, CLOSE_MATCH, NAME_MATCH_ACCOUNT_DIFFERS or
  NO_MATCH, mirroring the outcomes UK banks show for Confirmation of Payee.
* Confusable names. "Northgаte Supplies" with a Cyrillic "а" renders the same
  as the real supplier. We fold names to a visual skeleton (a small subset of
  the Unicode TR39 confusables table plus NFKC and zero width removal) before
  comparing.
"""
from __future__ import annotations

import difflib
import re
import unicodedata
from dataclasses import dataclass

# Small, explicit subset of TR39 confusables: Cyrillic and Greek letters that
# render like Latin ones, plus common digit/letter swaps.
_CONFUSABLE = str.maketrans({
    "а": "a", "е": "e", "о": "o", "р": "p", "с": "c", "у": "y", "х": "x", "і": "i", "ј": "j",
    "ѕ": "s", "ԁ": "d", "ɡ": "g", "һ": "h", "ӏ": "l", "ո": "n", "ս": "u",
    "А": "a", "В": "b", "Е": "e", "К": "k", "М": "m", "Н": "h", "О": "o", "Р": "p", "С": "c",
    "Т": "t", "Х": "x", "Ү": "y",
    "α": "a", "ο": "o", "ρ": "p", "ν": "v", "τ": "t", "ι": "i", "κ": "k",
    "0": "o", "1": "l", "|": "l",
})
_ZERO_WIDTH = re.compile(r"[​-‏⁠﻿]")
_SUFFIX = re.compile(r"\b(ltd|limited|plc|llp|inc|co|company)\b\.?", re.I)


def skeleton(name: str) -> str:
    s = unicodedata.normalize("NFKC", _ZERO_WIDTH.sub("", name))
    s = s.translate(_CONFUSABLE).lower()
    s = _SUFFIX.sub("", s)
    return re.sub(r"[^a-z0-9]+", "", s)


def has_mixed_script(name: str) -> bool:
    scripts = set()
    for ch in name:
        if ch.isalpha():
            n = unicodedata.name(ch, "")
            scripts.add(n.split(" ")[0])
    return len(scripts) > 1


@dataclass(frozen=True)
class Payee:
    name: str
    sort_code: str
    account_number: str
    usual_currency: str = "GBP"
    typical_minor: int = 0          # typical payment size, minor units
    recurring_ok: bool = False


@dataclass(frozen=True)
class PayeeCheck:
    outcome: str                    # MATCH | CLOSE_MATCH | NAME_MATCH_ACCOUNT_DIFFERS | NO_MATCH
    payee: Payee | None             # the book entry the name resembles, if any
    confusable: bool                # name renders like a known payee but is not byte-identical
    account_owner: Payee | None     # who the book says owns this account, if anyone


class PayeeBook:
    def __init__(self, payees: list[Payee]):
        self.payees = payees
        self._by_account = {(p.sort_code, p.account_number): p for p in payees}

    def check(self, name: str, sort_code: str, account_number: str) -> PayeeCheck:
        owner = self._by_account.get((sort_code, account_number))
        sk = skeleton(name)
        best, best_score = None, 0.0
        for p in self.payees:
            score = 1.0 if skeleton(p.name) == sk else difflib.SequenceMatcher(None, skeleton(p.name), sk).ratio()
            if score > best_score:
                best, best_score = p, score
        resembles = best if best_score >= 0.85 else None
        confusable = bool(resembles and name != resembles.name and skeleton(resembles.name) == sk
                          and (has_mixed_script(name) or _ZERO_WIDTH.search(name) is not None
                               or name.casefold() != resembles.name.casefold()))
        if owner is not None:
            if name == owner.name:
                return PayeeCheck("MATCH", owner, False, owner)
            if skeleton(name) == skeleton(owner.name) and not has_mixed_script(name):
                return PayeeCheck("CLOSE_MATCH", owner, confusable, owner)
            return PayeeCheck("NO_MATCH", resembles, confusable, owner)
        if resembles is not None:
            return PayeeCheck("NAME_MATCH_ACCOUNT_DIFFERS", resembles, confusable, None)
        return PayeeCheck("NO_MATCH", None, False, None)
