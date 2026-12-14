"""Score a set of predicted labels against the hand-labelled gold set.

    python3 score.py data/haiku_gold.jsonl [--show-errors]

Predictions: JSONL with {"id", "label"}. Also scores two baselines that need no
predictions file: the heading labels and the app's keyword voice heuristic.
"""

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
LABELS = ["voice", "appearance", "habitat", "behaviour", "other"]


def load(path):
    with open(path) as f:
        return [json.loads(l) for l in f]


def prf(pairs, label):
    tp = sum(1 for g, p in pairs if g == label and p == label)
    fp = sum(1 for g, p in pairs if g != label and p == label)
    fn = sum(1 for g, p in pairs if g == label and p != label)
    prec = tp / (tp + fp) if tp + fp else 0.0
    rec = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
    return prec, rec, f1, tp + fn


def report(name, pairs):
    acc = sum(g == p for g, p in pairs) / len(pairs)
    print(f"\n== {name}  (n={len(pairs)})  accuracy {acc:.1%}")
    print(f"{'':12}{'prec':>7}{'rec':>7}{'f1':>7}{'n':>6}")
    for l in LABELS:
        p, r, f, n = prf(pairs, l)
        print(f"{l:12}{p:7.1%}{r:7.1%}{f:7.1%}{n:6}")


def confusion(pairs):
    m = Counter(pairs)
    print("\nconfusion (rows = gold, cols = predicted)")
    print(" " * 12 + "".join(f"{l[:6]:>8}" for l in LABELS))
    for g in LABELS:
        print(f"{g:12}" + "".join(f"{m[(g, p)]:8}" for p in LABELS))


def main():
    gold = {r["id"]: r for r in load(HERE / "data" / "gold.jsonl")}

    # Baseline 1: the app's keyword heuristic, as a voice / not-voice classifier.
    kw = [(r["label"] == "voice", r["kw_voice"]) for r in gold.values()]
    tp = sum(g and p for g, p in kw)
    print(f"keyword heuristic, voice: precision {tp / sum(p for _, p in kw):.1%}  "
          f"recall {tp / sum(g for g, _ in kw):.1%}")

    # Baseline 2: heading labels, where a heading gave one.
    hl = [(r["label"], r["heading_label"]) for r in gold.values() if r["heading_label"]]
    report("heading labels (sentences with a single-label heading)", hl)

    if len(sys.argv) < 2:
        return
    preds = {r["id"]: r["label"] for r in load(sys.argv[1])}
    missing = [i for i in gold if i not in preds]
    if missing:
        print(f"\n!! {len(missing)} gold ids have no prediction")
    pairs = [(gold[i]["label"], preds[i]) for i in gold if i in preds]
    report(Path(sys.argv[1]).name, pairs)
    confusion(pairs)

    by = defaultdict(list)
    for i in gold:
        if i in preds:
            by[gold[i]["stratum"]].append(gold[i]["label"] == preds[i])
    print("\naccuracy by stratum")
    for s, xs in sorted(by.items()):
        print(f"  {s:18}{sum(xs) / len(xs):6.1%}  (n={len(xs)})")

    if "--show-errors" in sys.argv:
        print("\nerrors")
        for i, r in gold.items():
            if i in preds and preds[i] != r["label"]:
                print(f"  {i} gold={r['label']:<10} pred={preds[i]:<10} [{r['section']}] {r['text'][:140]}")


if __name__ == "__main__":
    main()
