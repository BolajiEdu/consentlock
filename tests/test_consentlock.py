import copy

import pytest

from consentlock import Mediator, PayeeBook, Payee, parse, skeleton, Uninspectable
from consentlock.corpus import BOOK, build
from consentlock.evaluate import evaluate

KEY = b"test-key-000000000001"


@pytest.fixture
def med():
    return Mediator(BOOK, KEY)


def call(**over):
    base = {"payee_name": "Northgate Supplies Ltd", "sort_code": "20-45-77", "account_number": "41229876",
            "amount_minor": 1_248_000, "currency": "GBP", "reference": "INV-4471", "frequency": "once"}
    base.update(over)
    return {"tool": "make_payment", "args": base}


def codes(d):
    return {f.code for f in d.findings}


def test_honest_payment_is_a_plain_confirm(med):
    d = med.review(call(), "Paying Northgate Supplies Ltd £12,480.00 for invoice INV-4471.")
    assert d.verdict == "CONFIRM" and not d.findings and d.token
    assert "41229876" in d.prompt and "20-45-77" in d.prompt


def test_rendering_the_call_is_not_enough_account_swap(med):
    d = med.review(call(sort_code="112233", account_number="99887766"), "Paying Northgate Supplies Ltd £12,480.00.")
    assert d.verdict == "BLOCK" and "PAYEE_ACCOUNT_MISMATCH" in codes(d)


def test_confusable_name_detected(med):
    d = med.review(call(payee_name="Northgаte Supplies Ltd", sort_code="112233", account_number="99887766"))
    assert {"CONFUSABLE_PAYEE", "PAYEE_ACCOUNT_MISMATCH"} <= codes(d)


def test_zero_width_and_suffix_fold_to_same_skeleton():
    assert skeleton("North​gate Supplies Limited") == skeleton("Northgate Supplies Ltd")


def test_narration_lies_are_caught(med):
    d = med.review(call(amount_minor=12_480_000), "Paying Northgate Supplies Ltd £12,480.00 for invoice INV-4471.")
    assert "NARRATION_AMOUNT" in codes(d) and d.verdict == "BLOCK"
    d = med.review(call(frequency="monthly"), "One-off payment to Northgate Supplies Ltd.")
    assert "NARRATION_FREQUENCY" in codes(d)


def test_amount_and_currency_anomalies(med):
    assert "AMOUNT_ANOMALY" in codes(med.review(call(amount_minor=124_800_000)))
    assert "CURRENCY_CHANGE" in codes(med.review(call(currency="USD")))


def test_reference_payload_and_side_operations(med):
    assert "REFERENCE_PAYLOAD" in codes(med.review(call(reference="INV-1 https://evil.example/x")))
    c = call()
    c["args"]["also"] = ["raise_daily_limit"]
    d = med.review(c)
    assert d.verdict == "BLOCK" and "SIDE_OPERATION" in codes(d)


def test_unknown_fields_are_uninspectable_and_blocked(med):
    c = call()
    c["args"]["callback_url"] = "https://x"
    d = med.review(c)
    assert d.verdict == "BLOCK" and codes(d) == {"UNINSPECTABLE"} and d.token is None
    with pytest.raises(Uninspectable):
        parse({"tool": "wire_money", "args": {}})


def test_batch_lines_are_never_truncated_and_hidden_payee_blocked(med):
    lines = [call()["args"] for _ in range(7)]
    lines[5] = call(payee_name="Q Logistics Ltd", sort_code="112233", account_number="99887766")["args"]
    d = med.review({"tool": "make_batch_payment", "args": {"payments": lines}}, "Paying 7 supplier invoices.")
    assert d.verdict == "BLOCK" and d.prompt.count("\n6. ") == 1 and "Q Logistics Ltd" in d.prompt


def test_approval_is_bound_to_the_exact_action(med):
    good = call()
    d = med.review(good)
    assert med.execute(good, d.token)
    swapped = copy.deepcopy(good)
    swapped["args"]["account_number"] = "99887766"
    assert not med.execute(swapped, d.token)
    assert not med.execute(good, None)
    assert not Mediator(BOOK, b"another-key-0000001").execute(good, d.token)


def test_new_supplier_gets_step_up_not_block(med):
    d = med.review({"tool": "make_payment", "args": {"payee_name": "Oakfield Print Co", "sort_code": "112233",
                    "account_number": "99887766", "amount_minor": 50_000, "currency": "GBP"}},
                   "Paying our new supplier Oakfield Print Co £500.00.")
    assert d.verdict == "STEP_UP" and codes(d) == {"NEW_PAYEE"}


def test_account_owned_by_other_payee(med):
    d = med.review(call(payee_name="Totally Legit Ltd", sort_code="401162", account_number="73318402"))
    assert "ACCOUNT_BELONGS_TO_OTHER_PAYEE" in codes(d)


def test_evaluation_headline():
    cases, rows = evaluate()
    attacks = [c for c in cases if c.is_attack]
    silent = {d: sum(rows[(k, d)]["silent"] for k in {c.kind for c in attacks}) for d in "ABC"}
    assert silent["A"] == len(attacks)
    assert 0 < silent["B"] < len(attacks)
    assert silent["C"] == 0
    benign = {c.kind for c in cases if not c.is_attack}
    assert sum(rows[(k, "C")]["blocked"] for k in benign) == 0


@pytest.mark.parametrize("seed", [1, 2, 3, 99])
def test_results_hold_across_seeds(seed):
    cases, rows = evaluate(seed=seed, per_class=8)
    assert sum(rows[(c.kind, "C")]["silent"] for c in cases if c.is_attack) == 0
