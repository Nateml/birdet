"""Label sentences with Claude Haiku 5.5 through the Message Batches API.

    .venv/bin/python label.py submit gold      # pilot: the hand-labelled eval pool
    .venv/bin/python label.py submit train     # full run: every training sentence
    .venv/bin/python label.py collect gold     # wait for the batch, write labels
    .venv/bin/python label.py status gold

Inputs:  data/gold_pool.jsonl | data/train_sentences.jsonl   (from build.py)
Outputs: data/haiku_<set>.jsonl   one {"id", "label"} per sentence
         data/batches/<set>.json  batch id + request map, so collect can resume

Sentences are grouped per article (≤ CHUNK per request) so the model sees the
article title and each sentence's heading; a pronoun-led sentence ("Its song is…")
needs that context. The system prompt is GUIDELINES.md, so the model and the human
annotator work from the same rules.
"""

import json
import os
import sys
import time
from collections import defaultdict
from pathlib import Path

import anthropic
from anthropic.types.message_create_params import MessageCreateParamsNonStreaming
from anthropic.types.messages.batch_create_params import Request

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"
BATCHES = DATA / "batches"
MODEL = "claude-haiku-5-5"
CHUNK = 40
LABELS = ["voice", "appearance", "habitat", "behaviour", "other"]
INPUTS = {"gold": DATA / "gold_pool.jsonl", "train": DATA / "train_sentences.jsonl"}
# Batch prices, $/MTok (half of standard).
PRICE_IN, PRICE_OUT = 0.05, 0.25


def load_env() -> None:
    """Pick up ANTHROPIC_API_KEY from ml/.env (gitignored) if it isn't already set."""
    env = HERE / ".env"
    if os.environ.get("ANTHROPIC_API_KEY") or not env.exists():
        return
    for line in env.read_text().splitlines():
        k, _, v = line.partition("=")
        if k.strip() == "ANTHROPIC_API_KEY" and v.strip():
            os.environ["ANTHROPIC_API_KEY"] = v.strip().strip('"\'')


def system_prompt() -> str:
    guide = (HERE / "GUIDELINES.md").read_text()
    guide = guide.split("## Fields in")[0].strip()  # annotator file format isn't for the model
    return (
        "You label sentences from English Wikipedia articles about bird species, for a "
        "bird-call learning app that shows each sentence on one of five cards.\n\n"
        f"{guide}\n\n"
        "You will get an article title and numbered sentences, each with the section it "
        "came from. The section name is a hint, not the answer: label each sentence by "
        "its own content. Return a label for every number."
    )


SCHEMA = {
    "type": "object",
    "properties": {
        "labels": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "n": {"type": "integer"},
                    "label": {"type": "string", "enum": LABELS},
                },
                "required": ["n", "label"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["labels"],
    "additionalProperties": False,
}


def load(name: str) -> list[dict]:
    with open(INPUTS[name]) as f:
        return [json.loads(l) for l in f]


def chunks(rows: list[dict]):
    """Group rows by article, then cut each article into ≤ CHUNK sentences."""
    by_art = defaultdict(list)
    for r in rows:
        by_art[r["code"]].append(r)
    for code, rs in by_art.items():
        for i in range(0, len(rs), CHUNK):
            yield code, rs[i:i + CHUNK]


def user_message(rows: list[dict]) -> str:
    title = rows[0].get("title") or rows[0].get("common")
    lines = [f"Article: {title}", ""]
    for n, r in enumerate(rows, 1):
        sec = r["section"] if not r.get("parent") else f'{r["parent"]} > {r["section"]}'
        lines.append(f"{n}. [{sec}] {r['text']}")
    return "\n".join(lines)


def submit(name: str) -> None:
    BATCHES.mkdir(parents=True, exist_ok=True)
    state_path = BATCHES / f"{name}.json"
    if state_path.exists():
        sys.exit(f"{state_path} exists - a batch for '{name}' was already submitted. "
                 "Delete it to resubmit.")
    rows = load(name)
    system = system_prompt()
    requests, idmap = [], {}
    for k, (code, rs) in enumerate(chunks(rows)):
        cid = f"{name}-{k:05d}"
        idmap[cid] = [r["id"] for r in rs]
        requests.append(Request(
            custom_id=cid,
            params=MessageCreateParamsNonStreaming(
                model=MODEL,
                # Haiku 5.5 thinks by default and thinking counts toward max_tokens.
                max_tokens=4096,
                output_config={"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}},
                system=system,
                messages=[{"role": "user", "content": user_message(rs)}],
            ),
        ))
    client = anthropic.Anthropic()
    batch = client.messages.batches.create(requests=requests)
    state_path.write_text(json.dumps({"batch_id": batch.id, "ids": idmap}))
    print(f"submitted {batch.id}: {len(requests)} requests, {len(rows)} sentences")


def status(name: str) -> None:
    state = json.loads((BATCHES / f"{name}.json").read_text())
    b = anthropic.Anthropic().messages.batches.retrieve(state["batch_id"])
    print(b.id, b.processing_status, b.request_counts)


def collect(name: str) -> None:
    state = json.loads((BATCHES / f"{name}.json").read_text())
    client = anthropic.Anthropic()
    while True:
        b = client.messages.batches.retrieve(state["batch_id"])
        if b.processing_status == "ended":
            break
        print(f"{b.processing_status}  {b.request_counts}", flush=True)
        time.sleep(60)

    out, failed, missing = {}, [], 0
    tok_in = tok_out = 0
    for res in client.messages.batches.results(state["batch_id"]):
        ids = state["ids"][res.custom_id]
        if res.result.type != "succeeded":
            failed.append((res.custom_id, res.result.type))
            continue
        msg = res.result.message
        tok_in += msg.usage.input_tokens
        tok_out += msg.usage.output_tokens
        if msg.stop_reason != "end_turn":
            failed.append((res.custom_id, msg.stop_reason))
            continue
        text = next(b.text for b in msg.content if b.type == "text")
        got = {x["n"]: x["label"] for x in json.loads(text)["labels"]}
        for n, sid in enumerate(ids, 1):
            if n in got:
                out[sid] = got[n]
            else:
                missing += 1

    with open(DATA / f"haiku_{name}.jsonl", "w") as f:
        for sid, label in out.items():
            f.write(json.dumps({"id": sid, "label": label}) + "\n")
    cost = tok_in / 1e6 * PRICE_IN + tok_out / 1e6 * PRICE_OUT
    print(f"labelled {len(out)}  missing {missing}  failed requests {len(failed)}")
    print(f"tokens in {tok_in:,} out {tok_out:,}  ≈ ${cost:.2f}")
    for cid, why in failed[:20]:
        print("  failed:", cid, why)


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in {"submit", "status", "collect"} \
            or sys.argv[2] not in INPUTS:
        sys.exit(__doc__)
    load_env()
    {"submit": submit, "status": status, "collect": collect}[sys.argv[1]](sys.argv[2])
