# Sentence classifier data

Training data for a small encoder that routes Wikipedia sentences onto the species-notes cards
in `BirdDetail.svelte` (voice / appearance / habitat / behaviour / other), replacing the
heading + keyword rules in `src-tauri/src/services/info.rs`.

## Files (`data/`)

| File | What | Use |
|---|---|---|
| `train.jsonl` | Sentences from ~370 articles, labelled by Claude Haiku 5.5 | train |
| `dev.jsonl` | ~10% of training articles, same labelling | model selection |
| `gold.jsonl` | 641 sentences hand-labelled per `GUIDELINES.md`, weighted toward hard cases | **test only** |
| `silver.jsonl` | Heading-derived labels | baseline / ablation; noisy for voice |
| `raw/` | Cached Wikipedia extracts (CC BY-SA 4.0) | input to `build.py` |

Splits are by article: the 147 library birds plus ~8% of other species (hash of eBird code) are
eval-only, and dev is a further hash-split of the rest. No article appears in two splits.

Row fields: `id, code, title, section, parent, text, label, heading_label, kw_voice`
(gold adds `stratum` and `note`). Feed the model `text`, optionally with `section` — at runtime
the app has both.

## Pipeline

```bash
python3 fetch.py --n 600            # Wikipedia extracts -> data/raw/ (resumable, rate-limited)
python3 build.py                     # sections + sentences, splits, gold pool (frozen once written)
.venv/bin/python label.py submit train && .venv/bin/python label.py collect train
python3 merge.py                     # -> train.jsonl / dev.jsonl
python3 score.py data/haiku_gold.jsonl   # any {"id","label"} predictions vs gold
```

`label.py` needs `ANTHROPIC_API_KEY` in `ml/.env` (gitignored). Set up the venv with
`python3 -m venv .venv && .venv/bin/pip install anthropic requests`.

## Label quality (on gold)

| | Voice precision | Voice recall | Accuracy |
|---|---|---|---|
| App's keyword heuristic | 65.7% | 71.0% | – |
| Heading labels | 94.4% | 32.9% | 63.6% |
| Haiku 5.5 (the training labels) | 96.7% | 93.5% | 91.7% |

Gold over-samples hard cases (lead text, mixed headings, voice words outside voice sections),
so all three score lower here than on an average article. A trained encoder can't beat its
teacher by much, so ~90% / ~95% voice precision is the realistic ceiling.

## Licensing

Sentences are Wikipedia text (CC BY-SA 4.0). Fine for training; if the data files are ever
redistributed, they carry the same licence and need attribution.
