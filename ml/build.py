"""Turn cached extracts (ml/data/raw/) into sentence-level classification data.

    python3 ml/build.py

Writes:
  data/train_sentences.jsonl  every sentence of the training articles (for LLM labelling)
  data/silver.jsonl      weak labels from section headings (training)
  data/gold_pool.jsonl   held-out sentences to hand-annotate (evaluation)
  data/articles.json     which articles went to which split

Labels: voice | appearance | habitat | behaviour | other

Sectioning and sentence splitting are ports of `split_sections` / `split_sentences`
in src-tauri/src/services/info.rs, so sentence boundaries match what the app sees.
Articles are split train/eval *by article* so no eval article leaks into training.
The app's library birds always land in eval, since those are the ones the user reads.
"""

import hashlib
import json
import random
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
RAW = HERE / "data" / "raw"
OUT = HERE / "data"
SEED = 7
EVAL_FRACTION = 0.08  # of non-library articles, chosen by hash of the eBird code
MIN_SENTENCE = 25

LABELS = ["voice", "appearance", "habitat", "behaviour", "other"]

# Heading keyword -> label. Finer than the app's `classify`: it also names the
# "other" sections, so those become negatives instead of being thrown away.
HEADING_RULES = [
    ("voice", ["vocal", "voice", "call", "song", "sound"]),
    ("appearance", ["description", "appearance", "plumage", "identification",
                    "morpholog", "measurement", "moult", "molt"]),
    ("habitat", ["habitat", "distribution", "range"]),
    ("behaviour", ["behaviour", "behavior", "ecology", "diet", "feeding", "food",
                   "foraging", "breeding", "nesting", "reproduction", "migration",
                   "movements", "predat", "parasit", "life history"]),
    ("other", ["taxonomy", "systematic", "etymology", "subspecies", "conservation",
               "status", "threat", "relationship with humans", "culture", "evolution",
               "fossil", "phylogen", "names", "captivity", "aviculture", "naming",
               "classification", "folklore", "symbol", "hunting", "population"]),
]
SKIP_HEADINGS = ["see also", "references", "notes", "external links", "further reading", "cited texts",
                 "gallery", "sources", "bibliography", "citations", "footnotes"]

VOICE_WORDS = {"call", "calls", "calling", "song", "songs", "sing", "sings", "singing",
               "coo", "coos", "cooing", "note", "notes", "duet", "duets", "piping",
               "utter", "utters", "uttered", "voice"}
VOICE_STEMS = ("whistl", "trill", "chirp", "chatter", "warbl", "vocali", "cackl",
               "screech", "hoot", "croak", "squawk", "twitter", "chirrup", "yelp", "wail")


def heading_labels(h: str) -> set[str]:
    h = h.lower()
    found = set()
    for label, needles in HEADING_RULES:
        for n in needles:
            # whole-word start match, so "range" doesn't fire on "arrangement"
            if re.search(r"\b" + re.escape(n), h):
                found.add(label)
                break
    return found


def is_skip(h: str) -> bool:
    return any(s in h.lower() for s in SKIP_HEADINGS)


def parse_heading(line: str):
    if not line.startswith("==") or not line.endswith("==") or len(line) < 5:
        return None
    o = len(line) - len(line.lstrip("="))
    c = len(line) - len(line.rstrip("="))
    if o != c or o * 2 >= len(line):
        return None
    text = line[o:len(line) - c].strip()
    return (o, text) if text else None


def tidy(s: str) -> str:
    out, blanks = [], 0
    for line in s.splitlines():
        line = line.rstrip()
        if not line:
            blanks += 1
            continue
        if out:
            out.append("\n\n" if blanks else "\n")
        blanks = 0
        out.append(line)
    return "".join(out)


def split_sections(extract: str):
    lead, sections, cur, parent = [], [], None, None
    for line in extract.splitlines():
        h = parse_heading(line.strip())
        if h:
            if cur:
                sections.append(cur)
            level, text = h
            enclosing = parent if level >= 3 else None
            if level <= 2:
                parent = text
            cur = {"heading": text, "parent": enclosing, "body": []}
            continue
        (cur["body"] if cur else lead).append(line)
    if cur:
        sections.append(cur)
    out = []
    for s in sections:
        body = tidy("\n".join(s["body"]))
        if body:
            out.append({"heading": s["heading"], "parent": s["parent"], "body": body})
    return tidy("\n".join(lead)), out


def split_sentences(text: str) -> list[str]:
    out, start, i, n = [], 0, 0, len(text)
    while i < n:
        if text[i] in ".!?":
            j = i + 1
            spaced = False
            while j < n and text[j].isspace():
                spaced = True
                j += 1
            breaks = (spaced and text[j].isupper()) if j < n else True
            if breaks:
                out.append(text[start:i + 1].strip())
                start = i + 1
        i += 1
    if start < n:
        out.append(text[start:].strip())
    return [s for s in out if s]


def sentences_of(body: str) -> list[str]:
    out = []
    for para in body.split("\n\n"):
        # explaintext keeps single newlines inside a paragraph; join like the app
        out.extend(split_sentences(" ".join(para.split("\n"))))
    return [s for s in out if len(s) >= MIN_SENTENCE]


def kw_voice(s: str) -> bool:
    for w in re.split(r"[^\w-]+", s.lower()):
        if w and (w in VOICE_WORDS or w.startswith(VOICE_STEMS)):
            return True
    return False


def article_rows(art: dict):
    """Every sentence of an article with its heading-derived label (or None)."""
    lead, sections = split_sections(art["extract"])
    base = {"code": art["code"], "title": art["title"], "common": art["common"]}
    for s in sentences_of(lead):
        yield {**base, "section": "(lead)", "parent": None, "heading_label": None,
               "heading_kind": "lead", "text": s}
    for sec in sections:
        h, p = sec["heading"], sec["parent"]
        if is_skip(h) or (p and is_skip(p)):
            continue
        labels = heading_labels(h)
        if not labels and p:
            labels = heading_labels(p)
        if len(labels) == 1:
            kind, label = "single", next(iter(labels))
        elif labels:
            kind, label = "mixed", None
        else:
            kind, label = "unknown", None
        for s in sentences_of(sec["body"]):
            yield {**base, "section": h, "parent": p, "heading_label": label,
                   "heading_kind": kind, "text": s}


def main() -> None:
    arts = [json.loads(p.read_text()) for p in sorted(RAW.glob("*.json"))]
    arts = [a for a in arts if a.get("extract", "").strip()]
    rng = random.Random(SEED)

    def held_out(a):
        h = int(hashlib.md5(a["code"].encode()).hexdigest()[:8], 16) / 0xFFFFFFFF
        return a["library"] or h < EVAL_FRACTION

    eval_arts = [a for a in arts if held_out(a)]
    eval_codes = {a["code"] for a in eval_arts}
    train_arts = [a for a in arts if a["code"] not in eval_codes]

    # --- silver: single-label headings in training articles ---------------
    silver, counts = [], {l: 0 for l in LABELS}
    for a in train_arts:
        for r in article_rows(a):
            if r["heading_kind"] != "single":
                continue
            r["label"] = r.pop("heading_label")
            r["kw_voice"] = kw_voice(r["text"])
            r.pop("heading_kind")
            silver.append(r)
            counts[r["label"]] += 1
    for i, r in enumerate(silver):
        r["id"] = f"s{i:06d}"

    # --- every training sentence, for LLM labelling ----------------------
    # Lead, mixed and unknown sections included: those are exactly where heading
    # labels can't help, and a model labelling the sentence itself can.
    train_all = []
    for a in train_arts:
        for r in article_rows(a):
            r["kw_voice"] = kw_voice(r["text"])
            train_all.append(r)
    for i, r in enumerate(train_all):
        r["id"] = f"t{i:06d}"

    # --- gold pool: stratified sample from eval articles ------------------
    # Strata target the cases the heuristic gets wrong, plus a random slice to
    # measure how noisy the silver labels are.
    strata = {"lead": [], "mixed": [], "kw_outside_voice": [], "voice_no_kw": [],
              "unknown": [], "random_single": []}
    for a in eval_arts:
        for r in article_rows(a):
            r["kw_voice"] = kw_voice(r["text"])
            k = r["heading_kind"]
            if k == "lead":
                strata["lead"].append(r)
            elif k == "mixed":
                strata["mixed"].append(r)
            elif k == "unknown":
                strata["unknown"].append(r)
            elif r["heading_label"] == "voice" and not r["kw_voice"]:
                strata["voice_no_kw"].append(r)
            elif r["heading_label"] != "voice" and r["kw_voice"]:
                strata["kw_outside_voice"].append(r)
            else:
                strata["random_single"].append(r)
    # kw hits in the lead are the classic false positive ("so-called", "song thrush")
    strata["kw_outside_voice"] += [r for r in strata["lead"] if r["kw_voice"]]

    quota = {"lead": 120, "mixed": 100, "kw_outside_voice": 180, "voice_no_kw": 60,
             "unknown": 40, "random_single": 150}
    pool, seen = [], set()
    for name, rows in strata.items():
        rng.shuffle(rows)
        took = 0
        for r in rows:
            if took >= quota[name]:
                break
            key = (r["code"], r["text"])
            if key in seen:
                continue
            seen.add(key)
            pool.append({**r, "stratum": name})
            took += 1
    rng.shuffle(pool)
    for i, r in enumerate(pool):
        r["id"] = f"g{i:04d}"

    OUT.mkdir(exist_ok=True)
    with open(OUT / "silver.jsonl", "w") as f:
        for r in silver:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    with open(OUT / "train_sentences.jsonl", "w") as f:
        for r in train_all:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    # The gold pool is hand-annotated, so it's frozen once written: later fetches
    # add eval articles but must not reshuffle sentences someone already labelled.
    # (Those later eval articles are still kept out of training by the hash split.)
    gold_path = OUT / "gold_pool.jsonl"
    if gold_path.exists() and "--regen-gold" not in sys.argv:
        print("gold pool exists - kept (pass --regen-gold to rebuild)")
        pool = [json.loads(l) for l in open(gold_path)]
    else:
        with open(gold_path, "w") as f:
            for r in pool:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
    (OUT / "articles.json").write_text(json.dumps(
        {"train": sorted(a["code"] for a in train_arts),
         "eval": sorted(eval_codes)}, indent=1))

    print(f"articles: {len(arts)}  train={len(train_arts)} eval={len(eval_arts)}")
    print(f"train sentences (all): {len(train_all)}")
    print(f"silver: {len(silver)}  {counts}")
    print(f"silver kw_voice outside voice: "
          f"{sum(1 for r in silver if r['kw_voice'] and r['label'] != 'voice')}")
    print(f"gold pool: {len(pool)}  " +
          str({k: sum(1 for r in pool if r['stratum'] == k) for k in strata}))


if __name__ == "__main__":
    main()
