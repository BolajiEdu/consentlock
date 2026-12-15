"""
Usage:
  python -m consentlock eval [--seed 7] [--per-class 10]   compare approval designs on the corpus
  python -m consentlock review call.json --summary "..."    review one tool call against the demo payee book
"""
from __future__ import annotations

import argparse
import json
import sys

from .corpus import BOOK
from .evaluate import report
from .mediator import Mediator


def main(argv=None):
    p = argparse.ArgumentParser(prog="consentlock")
    sub = p.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("eval")
    e.add_argument("--seed", type=int, default=7)
    e.add_argument("--per-class", type=int, default=10)
    r = sub.add_parser("review")
    r.add_argument("call")
    r.add_argument("--summary", default="")
    a = p.parse_args(argv)
    if a.cmd == "eval":
        print(report(a.seed, a.per_class))
        return 0
    call = json.load(open(a.call))
    d = Mediator(BOOK, key=b"demo-key-change-me-0001").review(call, a.summary)
    print(f"VERDICT: {d.verdict}\n\n{d.prompt}\n")
    for f in d.findings:
        print(f"[{f.severity.upper():8}] {f.code}: {f.message}")
    return 0 if d.verdict != "BLOCK" else 2


if __name__ == "__main__":
    sys.exit(main())
