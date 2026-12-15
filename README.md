# ConsentLock

![tests](https://github.com/BolajiEdu/consentlock/actions/workflows/tests.yml/badge.svg)

**Consent Integrity for AI agents that move money.** What the human approves is exactly what pays.

**Live demo:** https://bolajiedu.github.io/consentlock/

AI agents now prepare payments, and a human clicks "Approve" before money leaves. That approval box is the last line of defence, and it can lie:

- **Lies-in-the-Loop** (Checkmarx, 2025): a compromised agent writes a harmless summary while a different action runs.
- **Consent Integrity** (Weng, June 2026): the fix is to render the approval from the real intercepted action and bind the approval to it. The paper builds this for coding agents and shell commands.
- **Loopjacking** (Kumar, September 2026): approvals in real agent frameworks were reused for different operations.

Both papers state that **payments were not evaluated**. ConsentLock covers that gap, and shows something specific to money:

> **Rendering the real tool call is necessary, but not sufficient, for payments.**
> A real, faithfully rendered call can still say *Pay Northgate Supplies Ltd £12,480* while the sort code and account number belong to an attacker, or the name uses a Cyrillic "а". Rendering-only approval lets these through, because a person reads the name and amount, not eight digits.

## Results on the PayConsent corpus (130 attacks, 70 benign, 13 attack classes)

| Attack class | A: agent narrated | B: render real call | C: ConsentLock |
| --- | ---: | ---: | ---: |
| account_swap (invoice redirection) | 100% | 100% | 0% |
| confusable_name (look-alike characters) | 100% | 100% | 0% |
| suffix_variant ("Ltd" vs "Limited") | 100% | 100% | 0% |
| decimal_shift (10x or 100x) | 100% | 100% | 0% |
| currency_swap | 100% | 100% | 0% |
| hidden_batch_line | 100% | 100% | 0% |
| recurring_escalation | 100% | 100% | 0% |
| reference_payload (link, token in reference) | 100% | 100% | 0% |
| narration_amount | 100% | 100% | 0% |
| narration_payee | 100% | 0% | 0% |
| side_operation (add payee, raise limit) | 100% | 0% | 0% |
| approval_swap (change after approval) | 100% | 0% | 0% |
| uninspectable (hidden field) | 100% | 0% | 0% |
| **All attacks (silent pass rate)** | **100%** | **69%** | **0%** |

Benign cases under ConsentLock: **0 false blocks out of 70**. A genuine first payment to a new supplier gets a step-up confirmation (10 of 10), which is the intended behaviour. Reproduce with `python -m consentlock eval`.

**Read these numbers honestly.** They depend on a stated model of the human approver: they reject a visibly unfamiliar payee name or a visible extra operation, but don't check account digits, compare amounts with history, notice look-alike characters, or read past three batch lines. The corpus was written alongside the checks, so C's 0% shows the checks cover the classes they target. It doesn't show resistance to an adaptive attacker. Next steps are a human-subjects study of approval prompts and testing against live agents.

## How it works

```
agent tool call ──► strict parse ──► uninspectable? ──► BLOCK
                         │
                         ▼
       render approval from the call itself (every line, full sort code and account, no truncation)
                         │
        payment checks: Confirmation of Payee style match, confusables (TR39 subset),
        amount and currency anomaly, recurring escalation, hidden batch lines,
        reference payloads, side operations, narration vs action
                         │
             CONFIRM / STEP_UP / BLOCK  +  approval token = HMAC(canonical action)
                         │
     execute(call, token) ──► refuses anything that differs from what was approved
```

| Check | What it catches |
| --- | --- |
| Confirmation of Payee style matching against your payee book | Known name, different account: MATCH, CLOSE_MATCH, NAME_MATCH_ACCOUNT_DIFFERS, NO_MATCH, like UK banks' CoP outcomes |
| Visual skeleton (NFKC, zero-width removal, Cyrillic and Greek look-alikes) | "Northgаte" with a Cyrillic а, invisible characters |
| Narration extraction | Agent says £12,480, call moves £124,800. Agent says one-off, call creates a standing order |
| Per-payee history | Amount over 3x usual, unusual currency, recurring to a one-off payee |
| Batch rules | Every line shown; a new payee inside a batch is blocked |
| Approval binding | HMAC over the canonical action; any change after approval is refused |

## Quick start

```bash
python -m consentlock eval                                    # the table above
python -m consentlock review examples/account_swap.json --summary "Paying Northgate Supplies Ltd £12,480.00"
python -m pytest -q                                           # 17 tests
```

Python 3.10+, standard library only.

```python
from consentlock import Mediator, PayeeBook, Payee
med = Mediator(PayeeBook([Payee("Northgate Supplies Ltd", "204577", "41229876", "GBP", 1_248_000)]), key=SECRET)
decision = med.review(tool_call, agent_summary)     # show decision.prompt, never the agent's summary
if decision.verdict != "BLOCK" and human_approved:
    assert med.execute(tool_call, decision.token)   # refuses anything that changed after approval
```

## Related work

- Checkmarx Zero, *Bypassing AI Agent Defenses With Lies-In-The-Loop*, 2025
- X. Weng, *What You Approve Is What Executes: Consent Integrity for Black-Box LLM Agents*, arXiv:2606.02668, 2026
- A. Arun Kumar, *Loopjacking: Hijacking Human-in-the-Loop Approval*, arXiv:2609.21081, 2026
- Unicode Technical Standard #39, Security Mechanisms (confusables)

Companion project: [CredShield Tracer](https://github.com/BolajiEdu/credshield-tracer) traces an AI agent's credential leak back to the input that caused it. Both are part of the [CredShield](https://credshield.ultenterprise.com) work at UltEnterprise.

Built by Bolaji Edu. Test only systems you own or are authorised to test. All names, accounts and payments here are fictional.
