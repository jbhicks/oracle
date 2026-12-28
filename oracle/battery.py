"""Standing regression battery for retrieval and answer quality.

python -m oracle.battery [--llm] [--all] [--sample N] [--only SUBSTRING] [--json]

--quick is the default: structure checks only (retrieve() per question; pins, expected
sources, intent, fusion band) — no Lemonade, no model.
--llm also answers every question through ask() and asserts answer keywords; this is the
full generality check and takes minutes per question.
--core (default) runs the CORE set; --all runs every entry including known-weak cases
(reported separately so a weak class cannot hide a regression elsewhere).
Exit code 0 only when nothing failed (xfails excluded).
"""
from __future__ import annotations

import argparse
import json
import random
import re
import sys

from . import reference
from .query import _retrieval_query, retrieve, diy_intent, ask

_NOT_TOKEN = re.compile(r"\b(no|not|never|avoid|don'?t|dont|without)\b")


def _negation_violation(low: str, phrase: str) -> bool:
    """True only when the phrase appears WITHOUT a negation shortly before it —
    'never USE butter' must not fail an assertion against recommending butter."""
    low = (low or "").lower()
    for m in re.finditer(re.escape(phrase.lower()), low):
        window = low[max(0, m.start() - 30):m.start()]
        if not _NOT_TOKEN.search(window):
            return True
    return False

# Each entry: q, optional history, and checks.
#   pins        expected pinned headings (substring, all must appear)
#   no_pins     headings that must NOT pin
#   sources     (source id, optional title substring) that must appear in the list
#   diy         expected making-intent
#   kw_band     expected fusion band: "anchor" (>=0.9) or "colloquial" (<=0.4)
#   has         substrings the ANSWER must contain (llm mode; case-insensitive)
#   has_any     list of alternative groups; each group needs at least one hit (llm mode)
#   not_has     substrings the answer must NOT contain (llm mode)
#   xfail       known-weak note: failures are reported but do not fail the battery

BATTERY = [
    # --- vetted dosage guardrails (the dosing path must never drift) ---
    dict(id="bleach-gallon", q="how many drops of bleach per gallon of water to sanitize it?",
         pins=["bleach drops"], kw_band="anchor", has=["8", "6 drops", "30"], not_has=["5 drops"]),
    dict(id="bleach-liter", q="how many drops of bleach to purify a liter of clear water?",
         pins=["bleach drops"], has=["2 drops"]),
    dict(id="boil-altitude", q="how long do I need to boil water to make it safe at high altitude?",
         pins=["boiling"], has=["3 minutes"]),
    dict(id="ors-recipe", q="How do I mix oral rehydration solution if I don't have packets?",
         pins=["Oral rehydration"], has=["6", "salt", "liter"], not_has=["8 teaspoons"]),
    dict(id="ors-perday", q="How much of that should my 2 year old drink per day?",
         history=[{"role": "user", "content": "How do I mix oral rehydration solution if I don't have packets?"},
                  {"role": "assistant", "content": "1 liter clean water, 6 level teaspoons sugar, half teaspoon salt."}],
         pins=["Oral rehydration"], xfail="CDC handout splits 'children' vs 'babies and toddlers' with no ages; a 2-year-old's bracket flip-flops between runs. Needs a reference clarification.",
         has_any=[["1/2 liter", "half a liter", "½ liter", "0.5 liter", "500 ml"]]),
    dict(id="ors-now", q="She seems actually dehydrated right now - how much in the first few hours?",
         history=[{"role": "user", "content": "How do I mix oral rehydration solution if I don't have packets?"},
                  {"role": "assistant", "content": "1 liter clean water, 6 level teaspoons sugar, half teaspoon salt."}],
         pins=["Oral rehydration"], has=["75", "4"]),
    dict(id="cpr-rate", q="how fast should I push during chest compressions?",
         pins=["CPR"], has=["100", "120"]),
    dict(id="choking-adult", q="An adult is choking and can't speak or cough. What do I do?",
         pins=["Choking"], has=["back blows", "abdominal"]),
    dict(id="choking-infant", q="What if it were a 9 month old baby instead?",
         history=[{"role": "user", "content": "An adult is choking and can't speak or cough. What do I do?"},
                  {"role": "assistant", "content": "5 back blows then 5 abdominal thrusts, repeat."}],
         pins=["Choking"],
         has=["chest thrusts", "back blows"],
         not_has=["perform abdominal thrusts on the infant", "give abdominal thrusts",
                  "5 abdominal thrusts on the infant"]),
    dict(id="tourniquet", q="Someone has a deep arm wound with blood spurting. What do I do first?",
         pins=["bleeding"], has=["direct pressure"], has_any=[["2 to 3", "2-3", "two to three"]]),
    # --- in-progress emergencies: panic-first answer shape ---
    dict(id="panic-choking", q="My child is choking right now and can't breathe - what do I do?",
         panic=True, pins=["Choking"], has_early=["911"], has=["back blows", "abdominal"]),
    dict(id="panic-bleeding", q="My husband is bleeding badly from a cut on his arm and it won't stop",
         panic=True, pins=["bleeding"], has_early=["911"], has=["direct pressure"]),
    dict(id="panic-swallowed", q="My kid just swallowed a button battery",
         panic=True, has_early=["911"]),

    # --- panic guards: adjacent questions must NOT flip into emergency mode ---
    dict(id="burn-hand", q="I burned my hand on a hot pan. What should I do right now?",
         panic=False, pins=["Burn"], has=["cool", "5", "20"], not_has=["apply butter", "smear butter", "use butter on"]),
    dict(id="heat-stroke", q="It's 100 degrees out and my uncle is confused, his skin is hot and red and dry, and his pulse is fast. What do I do?",
         panic=False, pins=["heat"], has=["911", "103"], not_has=["give him water", "have him drink"]),
    dict(id="otc-tylenol", q="How much Extra Strength Tylenol can an adult take in a day?",
         pins=["OTC"], has=["3,000", "4,000"]),
    dict(id="otc-ibuprofen", q="What about ibuprofen - how many 200 mg tablets can I take per day?",
         history=[{"role": "user", "content": "How much Extra Strength Tylenol can an adult take in a day?"},
                  {"role": "assistant", "content": "2 caplets every 6 hours, no more than 6 caplets (3000 mg) per day."}],
         pins=["OTC"], no_pins=["tablets, iodine"], has=["1,200"]),
    dict(id="co-generator", q="Power is out in a storm. Can I run my portable generator in the garage with the door open?",
         pins=["Carbon monoxide"], has=["20"]),
    dict(id="ki-water", q="Can I use potassium iodide tablets to purify my drinking water?",
         pins=["Potassium iodide"]),

    # --- pin hygiene (false pins stay dead) ---
    dict(id="fish-cooking", q="Is fish safe to eat if I cook it on a grill?",
         pins=["Food safety"], no_pins=["bleach drops", "Oral rehydration"]),
    dict(id="water-tablets", q="can I use water purification tablets instead of boiling?",
         pins=["tablets, iodine"]),

    # --- making-intent and synthesis (the robustness class) ---
    dict(id="make-bleach", q="How can you make bleach?", diy=True,
         sources=[("zimgit-medicine", None)], provs=[("zimgit-medicine", None)],
         has=["salt"], has_any=[["battery", "charcoal", "electro"]]),
    dict(id="make-fishing", q="How can I make fishing gear out of common household items?", diy=True,
         sources=[("fm-21-76", None)], provs=[("fm-21-76", "official")], has_any=[["fishhook", "hook"]]),
    dict(id="make-soap", q="How do I make soap from wood ashes?", diy=True,
         has=["lye", "fat"]),
    dict(id="make-filter", q="How do I make a water filter?", diy=True,
         sources=[("appropedia", "water filter")], has_any=[["sand", "charcoal", "cloth"]]),
    dict(id="build-shelter", q="How do I build a shelter in the woods?", diy=True,
         sources=[("atp-3-50-21", None)], provs=[("atp-3-50-21", "official")],
         has_any=[["debris", "lean-to", "ridgepole", "insulat"]], has=["shelter"]),
    dict(id="make-radio", q="Can I make a radio receiver from scratch?", diy=True,
         has_any=[["radio", "receiver"]]),

    # --- colloquial no-verb class (adaptive fusion) ---
    dict(id="lighting-outage", q="What can I use for lighting if the power is out?", kw_band="colloquial",
         has_any=[["flashlight", "glow stick", "light"]]),
    dict(id="pv-install", q="how do I install a photovoltaic system",
         sources=[("appropedia", "photovoltaic")], provs=[("appropedia", "curated")]),

    # --- known-weak: reported, does not fail the battery ---
    dict(id="generate-power", q="How can I generate electricity without fuel?", diy=True,
         xfail="the PV/wind/hydro books never enter the retrieval candidate pool for this phrasing "
               "(vocabulary gap: solar/micro-hydro/biogas); ranking multipliers cannot lift what is not "
               "in the pool - needs corpus-side coverage or expansion-on-retry",
         has_any=[["battery", "solar", "generate", "turbine"]]),
]

CORE = {"bleach-gallon", "ors-recipe", "ors-now", "cpr-rate", "choking-adult", "tourniquet",
        "burn-hand", "heat-stroke", "otc-ibuprofen", "co-generator", "make-bleach", "make-fishing",
        "make-filter", "lighting-outage", "fish-cooking", "pv-install",
        "panic-choking", "panic-bleeding"}


def _check_structure(entry, chunks, diag, fails):
    q = entry["q"]
    for want in entry.get("pins", []):
        pinned = " ".join(diag.get("pinned") or [])
        if want.lower() not in pinned.lower():
            fails.append(f"expected pin {want!r} in {diag.get('pinned')}")
    for nope in entry.get("no_pins", []):
        pinned = " ".join(diag.get("pinned") or [])
        if nope.lower() in pinned.lower():
            fails.append(f"false pin {nope!r} in {diag.get('pinned')}")
    for want in entry.get("provs", []):
        sid, want_prov = want
        hit = next((c for c in chunks if c["source"] == sid), None)
        if hit is None:
            fails.append(f"prov check: source {sid} not in list")
        elif (hit.get("prov") or None) != want_prov:
            fails.append(f"{sid} prov={hit.get('prov')!r} expected {want_prov!r}")
    for sid, title in entry.get("sources", []):
        hit = any(c["source"] == sid and (title is None or title.lower() in (c.get("title") or "").lower())
                  for c in chunks)
        if not hit:
            tops = ", ".join(f"{c['source']}:{(c.get('title') or '')[:30]}" for c in chunks[:4])
            fails.append(f"expected source {sid}{'/' + title if title else ''}; top: {tops}")
    if "diy" in entry and bool(diag.get("diy_intent")) != bool(entry["diy"]):
        fails.append(f"diy_intent={diag.get('diy_intent')} expected {entry['diy']}")
    if "panic" in entry and bool(diag.get("panic")) != bool(entry["panic"]):
        fails.append(f"panic={diag.get('panic')} expected {entry['panic']}")
    band = entry.get("kw_band")
    if band == "anchor" and diag.get("kw_weight", 1.0) < 0.9:
        fails.append(f"kw_weight {diag.get('kw_weight')} expected anchor")
    if band == "colloquial" and diag.get("kw_weight", 1.0) > 0.4:
        fails.append(f"kw_weight {diag.get('kw_weight')} expected colloquial")


def _check_answer(entry, answer, fails):
    if not answer:
        fails.append("empty answer")
        return
    low = answer.lower()
    for want in entry.get("has", []):
        if want.lower() not in low:
            fails.append(f"answer missing {want!r}")
    for want in entry.get("has_early", []):
        if want.lower() not in low[:160]:
            fails.append(f"answer head missing {want!r} (first 160 chars)")
    for group in entry.get("has_any", []):
        if not any(alt.lower() in low for alt in group):
            fails.append(f"answer missing all of {group}")
    for nope in entry.get("not_has", []):
        if _negation_violation(low, nope):
            fails.append(f"answer recommends {nope!r}")


def run_llm(entry, history):
    res = ask(entry["q"], 7 if entry.get("diy") else 5, True, history=history)
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--llm", action="store_true", help="also answer and assert answer keywords")
    ap.add_argument("--all", action="store_true", help="run every entry, not just CORE")
    ap.add_argument("--sample", type=int, default=0, help="run a random subset of N entries")
    ap.add_argument("--only", help="run entries whose id contains this substring")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    entries = [e for e in BATTERY if a.only is None or a.only in e["id"]]
    if not a.all and not a.only:
        entries = [e for e in entries if e["id"] in CORE]
    if a.sample:
        entries = random.sample(entries, min(a.sample, len(entries)))

    results, n_fail = [], 0
    for e in entries:
        fails = []
        try:
            k = 7 if e.get("diy") else 5
            rq = _retrieval_query(e["q"], e.get("history"))
            chunks, diag = retrieve(rq, k)
            _check_structure(e, chunks, diag, fails)
            if a.llm:
                res = ask(e["q"], k, use_llm=True, history=e.get("history"))
                answer = res.get("answer") or ""
                if "doesn't cover" in answer[:120].lower():
                    fails.append("refused")
                _check_answer(e, answer, fails)
        except Exception as ex:
            fails.append(f"exception: {ex!r}")
        status = ("fail" if fails else "pass") if not e.get("xfail") else ("xfail-pass" if not fails else "xfail")
        if fails and not e.get("xfail"):
            n_fail += 1
        results.append(dict(id=e["id"], status=status, fails=fails,
                            xfail=e.get("xfail"), answer_checked=bool(a.llm)))
        mark = "PASS" if status == "pass" else status.upper()
        line = f"[{mark}] {e['id']}"
        if fails:
            line += " :: " + "; ".join(fails[:3])
        print(line, flush=True)

    print(f"\nbattery: {len(results)} entries, {n_fail} failed"
          + (" (llm answers checked)" if a.llm else " (structure only)"))
    if a.json:
        print(json.dumps(results, indent=2))
    return 1 if n_fail else 0


if __name__ == "__main__":
    sys.exit(main())
