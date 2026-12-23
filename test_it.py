#!/usr/bin/env python3
"""Test the tool on examples where you already know the right answer.

  python3 test_it.py                              the 40 made-up shop messages
  python3 test_it.py mine.csv --kind yes_no --question "Is this message spam?"
  python3 test_it.py --question "First wording" --question "Second wording"

The CSV needs two columns: text, answer. For yes_no, the answer is yes or no.
Give --question more than once to compare wordings on the same examples.
"""
import argparse
import csv
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import decide_mcp as d

EXAMPLES = Path(__file__).resolve().parent / "examples" / "messages.csv"
QUESTION = "A small online shop that sells cups and plates got this message. What is it about?"
OPTIONS = ["sales: the person wants to buy something or asks about a product before buying",
           "support: a problem or question about an order, a delivery, an account or a product they already have",
           "billing: payments, invoices, receipts, refunds that are owed, or a wrong charge",
           "spam: unwanted offers, scams, or someone trying to sell something to the shop"]


def load(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = [{k: (r.get(k) or "").strip() for k in ("text", "answer")} for r in csv.DictReader(f)]
    rows = [r for r in rows if r["text"] and r["answer"]]
    if not rows:
        sys.exit("No examples found. The file needs two columns: text, answer.")
    return rows


def run(rows, question, kind, options):
    with ThreadPoolExecutor(4) as pool:
        return list(pool.map(lambda r: d.ask(question, kind, options, text=r["text"]), rows))


def report(rows, results):
    right = [g["answer"].lower() == r["answer"].lower() for r, g in zip(rows, results)]
    sure = [ok for ok, g in zip(right, results) if g["confidence"] >= .7]
    common, n = Counter(r["answer"].lower() for r in rows).most_common(1)[0]
    print(f"Right: {sum(right)} of {len(rows)} ({sum(right) / len(rows):.0%})")
    print(f"Always answering '{common}' would get {n} of {len(rows)} ({n / len(rows):.0%})")
    print(f"When it was at least 70% sure: {sum(sure)} of {len(sure)} right")
    for r, g, ok in zip(rows, results, right):
        if not ok:
            print(f"  WRONG  said {g['answer']} ({g['confidence']:.0%}), should be {r['answer']}: {r['text'][:80]}")
    return sum(right)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("csv", nargs="?", default=EXAMPLES)
    p.add_argument("--question", action="append")
    p.add_argument("--kind", choices=("yes_no", "choice"), default="choice")
    p.add_argument("--options", nargs="+", help="for choice: 'name: what it means' for each category")
    a = p.parse_args()
    own_file = Path(a.csv).resolve() != EXAMPLES
    if own_file and not a.question:
        p.error("your own file needs --question")
    if own_file and a.kind == "choice" and not a.options:
        p.error("choice needs --options")
    rows = load(a.csv)
    options = None if a.kind == "yes_no" else a.options or OPTIONS
    names = {"yes", "no"} if a.kind == "yes_no" else {d.split_option(o)[0].lower() for o in options}
    unknown = {r["answer"] for r in rows if r["answer"].lower() not in names}
    if unknown:
        p.error(f"these answers are not among the options: {', '.join(sorted(unknown))}")
    scores = []
    for q in a.question or [QUESTION]:
        print(f"\nQuestion: {q}")
        scores.append((report(rows, run(rows, q, a.kind, options)), q))
    if len(scores) > 1:
        best = max(scores)[0]
        winners = [q for s, q in scores if s == best]
        print(f"\nBest: {winners[0]}" if len(winners) == 1 else "\nIt's a tie. Try more examples.")
        print("Check the best one on new examples before you trust it.")


if __name__ == "__main__":
    try:
        main()
    except d.DecideError as e:
        sys.exit(f"Problem: {e}")
