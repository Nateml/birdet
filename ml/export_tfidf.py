"""Train the shipped TF-IDF sentence classifier and export it for the Rust app.

    .venv/bin/python export_tfidf.py

Trains exactly the model scored in baselines.py (section-prefixed input, C=1,
class-balanced, fit on train; voice threshold tuned on dev) so the published gold
numbers describe what ships. Writes:

  ../src-tauri/models/sentence_clf.json          the model (vocab, idf, coef, threshold)
  ../src-tauri/models/sentence_clf_fixture.json  inputs + expected probabilities, for the
                                                 Rust parity test

Everything the Rust side must reproduce is sklearn's TfidfVectorizer defaults plus
sublinear_tf: lowercase, word tokens = runs of >= 2 word chars, char_wb n-grams
padded with one space, tf -> 1 + ln(tf), x idf, L2-normalised per vectorizer, then
the two blocks concatenated; scores = softmax(W x + b).
"""

import json
from pathlib import Path

import numpy as np
from scipy.sparse import hstack
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression

from baselines import LABELS, VOICE, decide, load, model_input, summarize, tune_threshold, y

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / "src-tauri" / "models"
C = 1
FIXTURE_N = 120
DIGITS = 6  # significant digits kept in the exported floats


def rnd(xs):
    return [float(f"{x:.{DIGITS}g}") for x in xs]


def main():
    train, dev, gold = load("train"), load("dev"), load("gold")
    words = TfidfVectorizer(ngram_range=(1, 2), min_df=2, max_features=100_000, sublinear_tf=True)
    chars = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), min_df=3,
                            max_features=200_000, sublinear_tf=True)
    txt = lambda rows: [model_input(r) for r in rows]
    Xtr = hstack([words.fit_transform(txt(train)), chars.fit_transform(txt(train))]).tocsr()
    X = lambda rows: hstack([words.transform(txt(rows)), chars.transform(txt(rows))]).tocsr()

    clf = LogisticRegression(C=C, max_iter=3000, class_weight="balanced").fit(Xtr, y(train))
    t = tune_threshold(clf.predict_proba(X(dev)), y(dev))
    pgold = clf.predict_proba(X(gold))
    print(f"C={C} t={t:.3f}")
    print("  " + summarize("gold", y(gold), decide(pgold, t)))

    # Rust computes softmax(Wx + b) itself; make sure that *is* predict_proba.
    z = X(gold) @ clf.coef_.T + clf.intercept_
    soft = np.exp(z - z.max(1, keepdims=True))
    soft /= soft.sum(1, keepdims=True)
    assert np.allclose(soft, pgold, atol=1e-9), "predict_proba is not softmax(Wx+b)"
    assert list(clf.classes_) == list(range(len(LABELS)))

    def block(vec):
        vocab = sorted(vec.vocabulary_.items(), key=lambda kv: kv[1])
        assert [i for _, i in vocab] == list(range(len(vocab)))
        return {"terms": [term for term, _ in vocab], "idf": rnd(vec.idf_)}

    n_words = len(words.vocabulary_)
    model = {
        "format": 1,
        "labels": LABELS,
        "voice_threshold": round(t, 4),
        "word": {**block(words), "ngram": [1, 2]},
        "char_wb": {**block(chars), "ngram": [3, 5]},
        "n_word_features": n_words,
        "coef": [rnd(row) for row in clf.coef_],
        "intercept": rnd(clf.intercept_),
    }
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / "sentence_clf.json"
    path.write_text(json.dumps(model, ensure_ascii=False, separators=(",", ":")))
    print(f"-> {path.relative_to(HERE.parent)}  {path.stat().st_size / 1e6:.2f} MB  "
          f"({n_words:,} word + {len(chars.vocabulary_):,} char features)")

    # Fixture: gold sentences, hardest strata first, with sklearn's probabilities.
    # Includes non-ASCII text so the Rust tokenizer's Unicode handling is checked.
    order = sorted(range(len(gold)), key=lambda i: (gold[i]["stratum"] == "random_single", i))
    picked = order[:FIXTURE_N] + [i for i in range(len(gold))
                                  if any(ord(c) > 127 for c in gold[i]["text"])][:20]
    picked = list(dict.fromkeys(picked))
    fixture = [{"input": model_input(gold[i]),
                "proba": rnd(pgold[i]),
                "label": LABELS[decide(pgold[i:i + 1], t)[0]]} for i in picked]
    fpath = OUT / "sentence_clf_fixture.json"
    fpath.write_text(json.dumps(fixture, ensure_ascii=False, indent=0))
    print(f"-> {fpath.relative_to(HERE.parent)}  {len(fixture)} cases")


if __name__ == "__main__":
    main()
