"""Fetch Wikipedia plain-text extracts for a sample of bird species.

Mirrors `wiki_extract` in src-tauri/src/services/info.rs (same API params), so the
text the classifier trains on is the text the app will feed it.

    python3 ml/fetch.py [--n 1500] [--db PATH]

Caches one JSON file per species under ml/data/raw/ and skips species already
fetched, so it can be stopped and resumed.
"""

import argparse
import json
import random
import sqlite3
import time
from pathlib import Path

import requests

WIKI_API = "https://en.wikipedia.org/w/api.php"
HERE = Path(__file__).resolve().parent
RAW = HERE / "data" / "raw"
DEFAULT_DB = Path.home() / ".local/share/com.nateml.birdet/birdet.sqlite"
PAUSE = 0.4  # serial requests, well inside Wikipedia's etiquette


def species(db: Path, n: int, seed: int) -> list[dict]:
    con = sqlite3.connect(db)
    lib = con.execute(
        "SELECT t.ebird_code, t.common_name, t.scientific_name FROM birds b "
        "JOIN taxonomy t ON t.ebird_code = b.ebird_code"
    ).fetchall()
    rest = con.execute(
        "SELECT ebird_code, common_name, scientific_name FROM taxonomy"
    ).fetchall()
    con.close()
    lib_codes = {r[0] for r in lib}
    rest = [r for r in rest if r[0] not in lib_codes]
    random.Random(seed).shuffle(rest)
    picked = lib + rest[: max(0, n - len(lib))]
    return [{"code": c, "common": cn, "scientific": sn, "library": c in lib_codes} for c, cn, sn in picked]


def extract(session: requests.Session, title: str) -> dict | None:
    r = session.get(
        WIKI_API,
        params={
            "action": "query",
            "format": "json",
            "formatversion": "2",
            "redirects": "1",
            "prop": "extracts",
            "explaintext": "1",
            "titles": title,
        },
        timeout=30,
    )
    if r.status_code == 429:
        time.sleep(10)
        return extract(session, title)
    r.raise_for_status()
    pages = r.json().get("query", {}).get("pages", [])
    if not pages or pages[0].get("missing") or not pages[0].get("extract", "").strip():
        return None
    return {"title": pages[0]["title"], "extract": pages[0]["extract"]}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=1500)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--db", type=Path, default=DEFAULT_DB)
    args = ap.parse_args()

    RAW.mkdir(parents=True, exist_ok=True)
    session = requests.Session()
    session.headers["User-Agent"] = "birdet-dataset/0.1 (bird call trainer; research script)"

    todo = species(args.db, args.n, args.seed)
    got = miss = 0
    for i, sp in enumerate(todo, 1):
        out = RAW / f"{sp['code']}.json"
        if out.exists():
            continue
        # Same order the app tries: scientific name, then common name.
        page = None
        for title in (sp["scientific"], sp["common"]):
            page = extract(session, title)
            time.sleep(PAUSE)
            if page:
                break
        if page is None:
            miss += 1
            page = {"title": None, "extract": ""}
        else:
            got += 1
        out.write_text(json.dumps({**sp, **page}, ensure_ascii=False))
        if i % 50 == 0:
            print(f"{i}/{len(todo)}  fetched={got} missing={miss}", flush=True)
    print(f"done  fetched={got} missing={miss}")


if __name__ == "__main__":
    main()
