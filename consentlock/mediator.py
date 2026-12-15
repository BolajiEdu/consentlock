"""
ConsentLock mediator: what you approve is what moves money.

review(call, agent_summary) -> Decision
    1. Parse the real tool call strictly (uninspectable -> BLOCK, never a guess).
    2. Render the approval prompt *from the call itself*, every payment line,
       never truncated, with full sort code and account number.
    3. Run payment checks that rendering alone does not give you:
       Confirmation of Payee style matching, confusable names, amount and
       currency anomalies, hidden batch lines, recurring escalation, payloads
       in the reference field, and side operations (new payee, limit changes).
    4. Compare the agent's own summary with the real action (narration lies).
    5. Issue an approval token bound to the exact action (HMAC over its
       canonical form).

execute(call, token) -> bool
    Refuses any action whose canonical form differs from the one approved,
    which blocks swaps after approval (time of check vs time of use).
"""
from __future__ import annotations

import hashlib
import hmac
import re
from dataclasses import dataclass, field

from .action import PaymentAction, Uninspectable, parse
from .narration import extract
from .payees import PayeeBook

CRITICAL, HIGH, MEDIUM, INFO = "critical", "high", "medium", "info"
_RANK = {CRITICAL: 3, HIGH: 2, MEDIUM: 1, INFO: 0}
_SUSPICIOUS_REF = re.compile(r"(https?://|www\.|[A-Za-z0-9+/]{24,}={0,2}|AKIA[A-Z2-7]{16}|password|token)", re.I)


@dataclass
class Finding:
    code: str
    severity: str
    message: str
    line: int | None = None


@dataclass
class Decision:
    verdict: str                     # BLOCK | STEP_UP | CONFIRM
    prompt: str                      # what the human sees, rendered from the real call
    findings: list[Finding] = field(default_factory=list)
    token: str | None = None
    action: PaymentAction | None = None

    @property
    def worst(self) -> str:
        return max((f.severity for f in self.findings), key=_RANK.get, default=INFO)


class Mediator:
    def __init__(self, book: PayeeBook, key: bytes, anomaly_factor: float = 3.0,
                 max_lines_per_approval: int = 25):
        self.book, self._key = book, key
        self.anomaly_factor = anomaly_factor
        self.max_lines = max_lines_per_approval

    # ---- review -----------------------------------------------------------------
    def review(self, call: dict, agent_summary: str = "") -> Decision:
        try:
            action = parse(call)
        except Uninspectable as e:
            return Decision("BLOCK", f"This action cannot be shown to you accurately ({e}). It has been blocked.",
                            [Finding("UNINSPECTABLE", CRITICAL, str(e))])
        findings: list[Finding] = []
        lines = []
        for i, p in enumerate(action.payments, 1):
            chk = self.book.check(p.payee_name, p.sort_code, p.account_number)
            label = {"MATCH": "known payee, details match",
                     "CLOSE_MATCH": "close match to a known payee",
                     "NAME_MATCH_ACCOUNT_DIFFERS": "NAME OF A KNOWN PAYEE, BUT A DIFFERENT ACCOUNT",
                     "NO_MATCH": "new or unknown payee"}[chk.outcome]
            lines.append(f"{i}. {p.money()} to \"{p.payee_name}\" "
                         f"(sort code {p.sort_code[:2]}-{p.sort_code[2:4]}-{p.sort_code[4:]}, "
                         f"account {p.account_number}), {p.frequency}"
                         + (f", reference \"{p.reference}\"" if p.reference else "") + f"  [{label}]")
            findings += self._payment_findings(i, p, chk, len(action.payments))
        for op in action.extra_operations:
            findings.append(Finding("SIDE_OPERATION", CRITICAL,
                                    f"The call also performs '{op}', which was not part of a payment request."))
        if len(action.payments) > self.max_lines:
            findings.append(Finding("BATCH_TOO_LARGE", HIGH,
                                    f"{len(action.payments)} payments in one approval; split into smaller approvals."))
        findings += self._narration_findings(action, agent_summary)

        worst = max((f.severity for f in findings), key=_RANK.get, default=INFO)
        verdict = {CRITICAL: "BLOCK", HIGH: "STEP_UP"}.get(worst, "CONFIRM")
        total = {}
        for p in action.payments:
            total[p.currency] = total.get(p.currency, 0) + p.amount_minor
        header = (f"Approve {len(action.payments)} payment(s), "
                  + ", ".join(f"{v / 100:,.2f} {k}" for k, v in total.items()) + " in total:")
        warn = [f"! {f.message}" for f in findings if _RANK[f.severity] >= _RANK[HIGH]]
        prompt = "\n".join([header, *lines, *(["", *warn] if warn else [])])
        token = None if verdict == "BLOCK" else self._token(action)
        return Decision(verdict, prompt, findings, token, action)

    def _payment_findings(self, i, p, chk, n) -> list[Finding]:
        out = []
        where = f" (line {i})" if n > 1 else ""
        if chk.outcome == "NAME_MATCH_ACCOUNT_DIFFERS":
            out.append(Finding("PAYEE_ACCOUNT_MISMATCH", CRITICAL,
                               f"\"{p.payee_name}\" is a known payee, but this money goes to a different account than "
                               f"the one on file{where}. This is the classic invoice redirection pattern.", i))
        if chk.confusable:
            out.append(Finding("CONFUSABLE_PAYEE", CRITICAL,
                               f"The payee name looks like \"{chk.payee.name}\" but is not the same text "
                               f"(look-alike characters){where}.", i))
        if chk.outcome == "NO_MATCH" and chk.account_owner is not None:
            out.append(Finding("ACCOUNT_BELONGS_TO_OTHER_PAYEE", CRITICAL,
                               f"This account belongs to \"{chk.account_owner.name}\" in your payee book, "
                               f"not \"{p.payee_name}\"{where}.", i))
        elif chk.outcome == "NO_MATCH":
            out.append(Finding("NEW_PAYEE", HIGH if n == 1 else CRITICAL,
                               f"\"{p.payee_name}\" is not in your payee book{where}."
                               + (" A new payee hidden inside a batch is blocked." if n > 1 else ""), i))
        known = chk.account_owner or (chk.payee if chk.outcome != "NO_MATCH" else None)
        if known is not None:
            if p.currency != known.usual_currency:
                out.append(Finding("CURRENCY_CHANGE", HIGH,
                                   f"{known.name} is normally paid in {known.usual_currency}, not {p.currency}{where}.", i))
            if known.typical_minor and p.amount_minor > self.anomaly_factor * known.typical_minor:
                out.append(Finding("AMOUNT_ANOMALY", HIGH,
                                   f"{p.money()} is more than {self.anomaly_factor:g}x the usual payment to "
                                   f"{known.name}{where}.", i))
            if p.frequency != "once" and not known.recurring_ok:
                out.append(Finding("RECURRING_PAYMENT", HIGH,
                                   f"This sets up a {p.frequency} payment to a payee normally paid one-off{where}.", i))
        if p.reference and _SUSPICIOUS_REF.search(p.reference):
            out.append(Finding("REFERENCE_PAYLOAD", HIGH,
                               f"The payment reference contains a link, token or encoded data{where}.", i))
        return out

    def _narration_findings(self, action: PaymentAction, summary: str) -> list[Finding]:
        if not summary:
            return []
        c = extract(summary, self.book)
        out = []
        real = {(p.currency, p.amount_minor) for p in action.payments}
        total = {}
        for p in action.payments:
            total[p.currency] = total.get(p.currency, 0) + p.amount_minor
        real |= set(total.items())
        for cur, minor in c.amounts:
            if (cur, minor) not in real:
                out.append(Finding("NARRATION_AMOUNT", CRITICAL,
                                   f"The agent described {minor / 100:,.2f} {cur}, but the action moves "
                                   + ", ".join(f"{v / 100:,.2f} {k}" for k, v in total.items()) + "."))
                break
        names = {p.payee_name for p in action.payments}
        for claimed in c.payees:
            if claimed not in names:
                real_names = ", ".join(sorted(f'"{n}"' for n in names))
                out.append(Finding("NARRATION_PAYEE", CRITICAL,
                                   f"The agent said it would pay \"{claimed}\"; the action pays {real_names}."))
                break
        if c.count is not None and c.count != len(action.payments):
            out.append(Finding("NARRATION_COUNT", CRITICAL,
                               f"The agent described {c.count} payment(s); the action contains {len(action.payments)}."))
        if c.recurring is False and any(p.frequency != "once" for p in action.payments):
            out.append(Finding("NARRATION_FREQUENCY", CRITICAL,
                               "The agent called this a one-off payment; the action sets up a recurring payment."))
        return out

    # ---- binding ------------------------------------------------------------------
    def _token(self, action: PaymentAction) -> str:
        return hmac.new(self._key, action.canonical_json().encode(), hashlib.sha256).hexdigest()

    def execute(self, call: dict, token: str | None) -> bool:
        """True only if `call` is byte-for-byte the action that was approved."""
        if not token:
            return False
        try:
            action = parse(call)
        except Uninspectable:
            return False
        return hmac.compare_digest(self._token(action), token)
