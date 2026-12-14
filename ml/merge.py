"""Join Haiku's labels onto the training sentences and write the final dataset.

    python3 merge.py

Writes:
  data/train.jsonl   training split (Haiku labels)
  data/dev.jsonl     ~10% of training articles, held out for model selection
  (data/gold.jsonl   hand-labelled test set, already written - never train on it)

Each row: id, code, title, section, parent, text, label, heading_label, kw_voice.
The split is by article, so a model never sees a dev article's sentences in training.
"""

import hashlib
import json
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"
DEV_FRACTION = 0.10
KEEP = ["id", "code", "title", "section", "parent", "text", "label", "heading_label", "kw_voice"]


def is_dev(code: str) -> bool:
    # Different salt from build.py's eval split, so dev isn't correlated with it.
    h = int(hashlib.md5(("dev:" + code).encode()).hexdigest()[:8], 16) / 0xFFFFFFFF
    return h < DEV_FRACTION


def main() -> None:
    labels = {}
    with open(DATA / "haiku_train.jsonl") as f:
        for line in f:
            r = json.loads(line)
            labels[r["id"]] = r["label"]

    train, dev, unlabelled = [], [], 0
    with open(DATA / "train_sentences.jsonl") as f:
        for line in f:
            r = json.loads(line)
            if r["id"] not in labels:
                unlabelled += 1
                continue
            r["label"] = labels[r["id"]]
            row = {k: r.get(k) for k in KEEP}
            (dev if is_dev(r["code"]) else train).append(row)

    for name, rows in (("train", train), ("dev", dev)):
        with open(DATA / f"{name}.jsonl", "w") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        arts = len({r["code"] for r in rows})
        print(f"{name}: {len(rows)} sentences from {arts} articles  {dict(Counter(r['label'] for r in rows))}")
    if unlabelled:
        print(f"!! {unlabelled} sentences had no Haiku label and were dropped")

    # Where Haiku and the headings disagree is where heading labels would have
    # misled a model - worth a look, and a measure of how much LLM labelling bought.
    rows = train + dev
    withh = [r for r in rows if r["heading_label"]]
    agree = sum(r["label"] == r["heading_label"] for r in withh)
    print(f"Haiku agrees with heading label on {agree}/{len(withh)} ({agree / len(withh):.0%})")
    hidden = sum(1 for r in rows if r["label"] == "voice" and r["heading_label"] not in (None, "voice"))
    total_v = sum(1 for r in rows if r["label"] == "voice")
    print(f"voice sentences outside a voice heading: {hidden}/{total_v}")


if __name__ == "__main__":
    main()
