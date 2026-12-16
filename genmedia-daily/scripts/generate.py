"""Generate today's US GenMedia edition.

Reads prompts/us_genmedia.md, lets Claude research the web, and writes:
  site/editions.json                 (the page's data, newest edition added)
  reports/us_genmedia_log.json       (dedup log, new items appended)
  reports/US_Brief_YYYY-MM-DD.md     (markdown copy of the edition)

Needs ANTHROPIC_API_KEY in the environment.
"""
import json
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import anthropic

ROOT = Path(__file__).resolve().parent.parent
PROMPT = ROOT / "prompts" / "us_genmedia.md"
EDITIONS = ROOT / "site" / "editions.json"
LOG = ROOT / "reports" / "us_genmedia_log.json"

MODEL = "claude-opus-5-5"
MAX_CONTINUATIONS = 12  # pause_turn re-sends before giving up

RUNNER_NOTES = """
# Runner notes (this run is automated, no Exa tool)
- Use the web_search tool instead of Exa. Put `site:x.com`, `site:linkedin.com/posts`,
  `site:huggingface.co/papers`, `site:arxiv.org` in queries. You cannot pass includeDomains or
  startPublishedDate, so check each result's date yourself and keep only items inside the window.
- Never cite mirror sites (nitter, teapawt and similar) as X posts. If a person has no result on
  x.com or linkedin.com inside the window, write exactly "No indexed posts in the last 48h."
- Today's date and the 48h window are given in the user message.
- Skip anything whose URL or name is already in the existing log (given in the user message).
- Mark each item's confidence: "primary" (original announcement or paper seen),
  "secondary" (only a report about it seen), "unverified" (single low-quality source).
- Do NOT write files. Your final message must be ONLY one JSON object, no prose, no code fence:
{
  "talent":  [{"t": str, "d": str, "why": str, "conf": "primary|secondary|unverified", "links": [[label, url], ...]}],
  "watch":   [[who, status], ...],            // one row per watchlist group
  "models":  [{"name": str, "org": str, "modality": str, "claim": str, "url": str}],
  "funding": [{"t": str, "d": str, "why": str, "conf": "...", "links": [[label, url], ...]}],
  "stealth": str,                             // VC job-board findings, or say none dated inside the window
  "caveat":  str,                             // what you could not verify
  "log":     [{"name": str, "url": str, "date": "YYYY-MM-DD", "category": str}]
}
- Every url must be a full https URL you actually saw. No invented links.
"""


def today_pt() -> datetime:
    return datetime.now(ZoneInfo("America/Los_Angeles"))


def load_json(path: Path, default):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def run_model(system: str, user: str) -> str:
    client = anthropic.Anthropic()
    tools = [
        {"type": "web_search_20260318", "name": "web_search", "max_uses": 40},
        {"type": "web_fetch_20260318", "name": "web_fetch", "max_uses": 15},
    ]
    messages = [{"role": "user", "content": user}]
    for _ in range(MAX_CONTINUATIONS):
        with client.beta.messages.stream(
            model=MODEL,
            max_tokens=64000,
            system=system,
            tools=tools,
            messages=messages,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        ) as stream:
            resp = stream.get_final_message()
        if resp.stop_reason == "pause_turn":
            messages.append({"role": "assistant", "content": resp.content})
            continue
        if resp.stop_reason == "refusal":
            raise RuntimeError(f"Model refused: {resp.stop_details}")
        if resp.stop_reason == "max_tokens":
            raise RuntimeError("Hit max_tokens before finishing the JSON")
        return "".join(b.text for b in resp.content if b.type == "text")
    raise RuntimeError("Too many pause_turn continuations")


def parse_json(text: str) -> dict:
    text = text.strip()
    text = re.sub(r"^```(?:json)?|```$", "", text, flags=re.M).strip()
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < 0:
        raise ValueError("No JSON object in model output")
    return json.loads(text[start : end + 1])


def https(u) -> bool:
    return isinstance(u, str) and u.startswith("https://")


def clean(data: dict, known_urls: set) -> dict:
    """Keep only well-formed items with https links, drop anything already logged."""
    def keep_card(c):
        links = [[l, u] for l, u in c.get("links", []) if https(u)]
        c["links"] = links
        return bool(c.get("t")) and bool(links) and not any(u in known_urls for _, u in links)

    out = {
        "talent": [c for c in data.get("talent", []) if keep_card(c)],
        "funding": [c for c in data.get("funding", []) if keep_card(c)],
        "models": [m for m in data.get("models", []) if https(m.get("url")) and m["url"] not in known_urls],
        "watch": [w for w in data.get("watch", []) if isinstance(w, list) and len(w) == 2],
        "stealth": str(data.get("stealth", "")),
        "caveat": str(data.get("caveat", "")),
        "log": [x for x in data.get("log", []) if https(x.get("url")) and x["url"] not in known_urls],
    }
    for c in out["talent"] + out["funding"]:
        if c.get("conf") not in ("primary", "secondary", "unverified"):
            c["conf"] = "unverified"
    return out


def markdown(date: str, window: str, e: dict) -> str:
    L = [f"# US Generative Media Brief: {date}", "", f"Window: {window}", "", "## Top Lab & Talent Moves", ""]
    for c in e["talent"]:
        L.append(f"- **{c['t']}** ({c['conf']}). {c['d']} " + " · ".join(f"[{l}]({u})" for l, u in c["links"]))
    L += ["", "Watchlist status:", ""] + [f"- {a}: {b}" for a, b in e["watch"]]
    L += ["", "## New Models & Papers", "", "| Name | Org | Modality | Key claim |", "|---|---|---|---|"]
    L += [f"| [{m['name']}]({m['url']}) | {m['org']} | {m['modality']} | {m['claim']} |" for m in e["models"]]
    L += ["", "## Stealth & Funding Signals", ""]
    for c in e["funding"]:
        L.append(f"- **{c['t']}** ({c['conf']}). {c['d']} " + " · ".join(f"[{l}]({u})" for l, u in c["links"]))
    L += ["", f"VC job boards: {e['stealth']}", "", f"Coverage notes: {e['caveat']}", ""]
    return "\n".join(L)


def main() -> int:
    now = today_pt()
    date = now.strftime("%Y-%m-%d")
    since = (now - timedelta(hours=48)).strftime("%b %d, %Y")
    window = f"{since} – {now.strftime('%b %d, %Y')}"

    editions = load_json(EDITIONS, {"editions": {}})
    log = load_json(LOG, [])
    known = {x["url"] for x in log}

    system = PROMPT.read_text(encoding="utf-8") + "\n" + RUNNER_NOTES
    user = (
        f"Today is {date} (US Pacific). The 48-hour window is {window}.\n"
        f"Existing log (skip these URLs): {json.dumps(sorted(known))}\n"
        "Run the workflow now and return the single JSON object."
    )
    data = clean(parse_json(run_model(system, user)), known)

    total = len(data["talent"]) + len(data["models"]) + len(data["funding"])
    if total == 0:
        print("Model returned no new items; nothing written.")
        return 0

    edition = {
        "date": date,
        "label": now.strftime("%b %d, %Y").replace(" 0", " "),
        "window": window,
        **{k: data[k] for k in ("talent", "watch", "models", "funding", "stealth", "caveat")},
    }
    editions["editions"][date] = edition
    EDITIONS.write_text(json.dumps(editions, indent=1, ensure_ascii=False), encoding="utf-8")
    LOG.write_text(json.dumps(log + data["log"], indent=1, ensure_ascii=False), encoding="utf-8")
    (ROOT / "reports" / f"US_Brief_{date}.md").write_text(markdown(date, window, edition), encoding="utf-8")
    print(f"Wrote edition {date}: {len(data['talent'])} talent, {len(data['models'])} models, "
          f"{len(data['funding'])} funding, {len(data['log'])} logged")
    return 0


if __name__ == "__main__":
    sys.exit(main())
