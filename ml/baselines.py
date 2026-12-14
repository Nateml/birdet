"""Cheap baselines before fine-tuning anything.

    .venv/bin/python baselines.py tfidf      # TF-IDF + logistic regression
    .venv/bin/python baselines.py minilm     # frozen MiniLM embeddings + logistic regression

Model selection (C, voice threshold) uses dev only; gold is scored once at the end.
Each run writes data/pred_<name>_gold.jsonl, scoreable with score.py.

Voice decision: predict voice when P(voice) >= t, else the best other class. t is tuned on
dev for F0.5 (precision weighted double): a junk sentence on the voice card is worse than a
missing one.
"""

import json
import sys
from pathlib import Path

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import fbeta_score, precision_recall_fscore_support

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"
LABELS = ["voice", "appearance", "habitat", "behaviour", "other"]
VOICE = LABELS.index("voice")


def load(name):
    with open(DATA / f"{name}.jsonl") as f:
        return [json.loads(l) for l in f]


def model_input(r, with_section=True):
    if not with_section:
        return r["text"]
    sec = r["section"] if not r.get("parent") else f'{r["parent"]} > {r["section"]}'
    return f"[{sec}] {r['text']}"


def decide(proba, t):
    """Threshold voice; otherwise argmax over the remaining classes."""
    rest = proba.copy()
    rest[:, VOICE] = -1
    pred = rest.argmax(1)
    pred[proba[:, VOICE] >= t] = VOICE
    return pred


def tune_threshold(proba, y):
    best = (0.5, -1)
    for t in np.arange(0.10, 0.95, 0.025):
        f = fbeta_score(y == VOICE, decide(proba, t) == VOICE, beta=0.5)
        if f > best[1]:
            best = (float(t), f)
    return best[0]


def summarize(tag, y, pred):
    p, r, f, _ = precision_recall_fscore_support(y, pred, labels=range(len(LABELS)), zero_division=0)
    acc = (y == pred).mean()
    macro = f.mean()
    return (f"{tag:6} acc {acc:6.1%}  macroF1 {macro:6.1%}  "
            f"voice P {p[VOICE]:6.1%} R {r[VOICE]:6.1%} F1 {f[VOICE]:6.1%}")


def fit_eval(name, Xtr, ytr, Xdev, ydev, Xgold, ygold, gold_rows, Cs):
    # Pick C on dev by voice F1 at the default argmax rule, then tune the threshold.
    best = None
    for C in Cs:
        clf = LogisticRegression(C=C, max_iter=3000, class_weight="balanced")
        clf.fit(Xtr, ytr)
        f = precision_recall_fscore_support(ydev, clf.predict(Xdev), labels=[VOICE], zero_division=0)[2][0]
        print(f"  C={C:<6} dev voice F1 {f:.1%}")
        if best is None or f > best[0]:
            best = (f, C, clf)
    _, C, clf = best
    pdev, pgold = clf.predict_proba(Xdev), clf.predict_proba(Xgold)
    t = tune_threshold(pdev, ydev)
    print(f"\n{name}: C={C}  voice threshold t={t:.3f} (tuned on dev)")
    print("  " + summarize("dev", ydev, decide(pdev, t)))
    pred = decide(pgold, t)
    print("  " + summarize("gold", ygold, pred))
    out = DATA / f"pred_{name}_gold.jsonl"
    with open(out, "w") as f:
        for r, k in zip(gold_rows, pred):
            f.write(json.dumps({"id": r["id"], "label": LABELS[k]}) + "\n")
    print(f"  -> {out.name}")
    return clf


def run_tfidf(train, dev, gold):
    from scipy.sparse import hstack
    from sklearn.feature_extraction.text import TfidfVectorizer

    for with_section in (True, False):
        tag = "tfidf" + ("" if with_section else "_nosection")
        words = TfidfVectorizer(ngram_range=(1, 2), min_df=2, max_features=100_000, sublinear_tf=True)
        chars = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), min_df=3, max_features=200_000, sublinear_tf=True)
        txt = lambda rows: [model_input(r, with_section) for r in rows]
        Xtr = hstack([words.fit_transform(txt(train)), chars.fit_transform(txt(train))]).tocsr()
        X = lambda rows: hstack([words.transform(txt(rows)), chars.transform(txt(rows))]).tocsr()
        print(f"\n### {tag}  ({Xtr.shape[1]:,} features)")
        clf = fit_eval(tag, Xtr, y(train), X(dev), y(dev), X(gold), y(gold), gold, Cs=[1, 4, 16, 64])
        if with_section:
            vocab = np.array(words.get_feature_names_out())
            top = np.argsort(clf.coef_[VOICE][: len(vocab)])[::-1][:25]
            print("  top voice word features:", ", ".join(vocab[top]))


def run_minilm(train, dev, gold):
    import torch
    from sentence_transformers import SentenceTransformer

    dev_name = "cuda" if torch.cuda.is_available() else "cpu"
    model = SentenceTransformer("sentence-transformers/all-MiniLM-L6-v2", device=dev_name)
    enc = lambda rows: model.encode([model_input(r) for r in rows], batch_size=128,
                                    normalize_embeddings=True, show_progress_bar=False)
    print(f"\n### minilm (frozen, {dev_name})")
    fit_eval("minilm", enc(train), y(train), enc(dev), y(dev), enc(gold), y(gold), gold,
             Cs=[0.5, 2, 8, 32])


def y(rows):
    return np.array([LABELS.index(r["label"]) for r in rows])


if __name__ == "__main__":
    which = sys.argv[1] if len(sys.argv) > 1 else ""
    if which not in {"tfidf", "minilm"}:
        sys.exit(__doc__)
    train, dev, gold = load("train"), load("dev"), load("gold")
    {"tfidf": run_tfidf, "minilm": run_minilm}[which](train, dev, gold)
