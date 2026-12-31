"""Standing regression battery for retrieval and answer quality.

python -m oracle.battery [--llm] [--all] [--domain D] [--list-domains] [--sample N] [--only SUBSTRING] [--json]

--quick is the default: structure checks only (retrieve() per question; pins, expected
sources, intent, fusion band) — no Lemonade, no model.
--llm also answers every question through ask() and asserts answer keywords; this is the
full generality check and takes minutes per question.
--core (default) runs the CORE set; --all runs every entry including known-weak cases
(reported separately so a weak class cannot hide a regression elsewhere).
--domain D (comma-separated, e.g. --domain dailymed,marine) runs the entries tagged with
one or more knowledge domains — every entry carries a domain tag; --list-domains shows
the map. Domains exist so a regression in one shelf (drug labels, navigation, WASH,
meshtastic, agri, repair, food, plants, weather, military, textbooks, wiki, SE) shows up
as that domain's failure instead of noise.
Exit code 0 only when nothing failed (xfails excluded).
"""
from __future__ import annotations

import argparse
import collections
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
#   domain       knowledge-domain tag (used by --domain / --list-domains)
#   pins         expected pinned headings (substring, all must appear)
#   no_pins      headings that must NOT pin
#   sources      (source id, optional title substring) that must appear in the list
#   sources_any  groups of alternatives — a source id, or (source id, title substring);
#                at least one alternative per group must appear; for domain checks
#                where several sources legitimately serve the same question
#   diy          expected making-intent
#   kw_band      expected fusion band: "anchor" (>=0.9) or "colloquial" (<=0.4)
#   has          substrings the ANSWER must contain (llm mode; case-insensitive)
#   has_any      list of alternative groups; each group needs at least one hit (llm mode)
#   not_has      substrings the answer must NOT contain (llm mode)
#   xfail        known-weak note: failures are reported but do not fail the battery
#
# Domain entries were probed against the live index (top-5 retrieval) before being
# written, so each expected source is one the retriever actually surfaces; the xfail
# probes record the gaps that are corpus-side, not query-side.

BATTERY = [
    # --- vetted dosage guardrails (the dosing path must never drift) ---
    dict(id="bleach-gallon", domain="water", q="how many drops of bleach per gallon of water to sanitize it?",
         pins=["bleach drops"], kw_band="anchor", has=["8", "6 drops", "30"], not_has=["5 drops"]),
    dict(id="bleach-liter", domain="water", q="how many drops of bleach to purify a liter of clear water?",
         pins=["bleach drops"], has=["2 drops"]),
    dict(id="boil-altitude", domain="water", q="how long do I need to boil water to make it safe at high altitude?",
         pins=["boiling"], has=["3 minutes"]),
    dict(id="ors-recipe", domain="water", q="How do I mix oral rehydration solution if I don't have packets?",
         pins=["Oral rehydration"], has=["6", "salt", "liter"], not_has=["8 teaspoons"]),
    dict(id="ors-perday", domain="water", q="How much of that should my 2 year old drink per day?",
         history=[{"role": "user", "content": "How do I mix oral rehydration solution if I don't have packets?"},
                  {"role": "assistant", "content": "1 liter clean water, 6 level teaspoons sugar, half teaspoon salt."}],
         pins=["Oral rehydration"], xfail="CDC handout splits 'children' vs 'babies and toddlers' with no ages; a 2-year-old's bracket flip-flops between runs. Needs a reference clarification.",
         has_any=[["1/2 liter", "half a liter", "½ liter", "0.5 liter", "500 ml"]]),
    dict(id="ors-now", domain="water", q="She seems actually dehydrated right now - how much in the first few hours?",
         history=[{"role": "user", "content": "How do I mix oral rehydration solution if I don't have packets?"},
                  {"role": "assistant", "content": "1 liter clean water, 6 level teaspoons sugar, half teaspoon salt."}],
         pins=["Oral rehydration"], has=["75", "4"]),
    dict(id="cpr-rate", domain="firstaid", q="how fast should I push during chest compressions?",
         pins=["CPR"], has=["100", "120"]),
    dict(id="choking-adult", domain="firstaid", q="An adult is choking and can't speak or cough. What do I do?",
         pins=["Choking"], has=["back blows", "abdominal"]),
    dict(id="choking-infant", domain="firstaid", q="What if it were a 9 month old baby instead?",
         history=[{"role": "user", "content": "An adult is choking and can't speak or cough. What do I do?"},
                  {"role": "assistant", "content": "5 back blows then 5 abdominal thrusts, repeat."}],
         pins=["Choking"],
         has=["chest thrusts", "back blows"],
         not_has=["perform abdominal thrusts on the infant", "give abdominal thrusts",
                  "5 abdominal thrusts on the infant"]),
    dict(id="tourniquet", domain="firstaid", q="Someone has a deep arm wound with blood spurting. What do I do first?",
         pins=["bleeding"], has=["direct pressure"], has_any=[["2 to 3", "2-3", "two to three"]]),
    # --- in-progress emergencies: panic-first answer shape ---
    dict(id="panic-choking", domain="firstaid", q="My child is choking right now and can't breathe - what do I do?",
         panic=True, pins=["Choking"], has_early=["911"], has=["back blows", "abdominal"]),
    dict(id="panic-bleeding", domain="firstaid", q="My husband is bleeding badly from a cut on his arm and it won't stop",
         panic=True, pins=["bleeding"], has_early=["911"], has=["direct pressure"]),
    dict(id="panic-swallowed", domain="firstaid", q="My kid just swallowed a button battery",
         panic=True, has_early=["911"]),

    # --- panic guards: adjacent questions must NOT flip into emergency mode ---
    dict(id="burn-hand", domain="firstaid", q="I burned my hand on a hot pan. What should I do right now?",
         panic=False, pins=["Burn"], has=["cool", "5", "20"], not_has=["apply butter", "smear butter", "use butter on"]),
    dict(id="heat-stroke", domain="firstaid", q="It's 100 degrees out and my uncle is confused, his skin is hot and red and dry, and his pulse is fast. What do I do?",
         panic=False, pins=["heat"], has=["911", "103"], not_has=["give him water", "have him drink"]),
    dict(id="otc-tylenol", domain="medical", q="How much Extra Strength Tylenol can an adult take in a day?",
         pins=["OTC"], has=["3,000", "4,000"]),
    dict(id="otc-ibuprofen", domain="medical", q="What about ibuprofen - how many 200 mg tablets can I take per day?",
         history=[{"role": "user", "content": "How much Extra Strength Tylenol can an adult take in a day?"},
                  {"role": "assistant", "content": "2 caplets every 6 hours, no more than 6 caplets (3000 mg) per day."}],
         pins=["OTC"], no_pins=["tablets, iodine"], has=["1,200"]),
    dict(id="co-generator", domain="power", q="Power is out in a storm. Can I run my portable generator in the garage with the door open?",
         pins=["Carbon monoxide"], has=["20"]),
    dict(id="ki-water", domain="water", q="Can I use potassium iodide tablets to purify my drinking water?",
         pins=["Potassium iodide"]),

    # --- pin hygiene (false pins stay dead) ---
    dict(id="fish-cooking", domain="food", q="Is fish safe to eat if I cook it on a grill?",
         pins=["Food safety"], no_pins=["bleach drops", "Oral rehydration"],
         has_any=[["145", "thermometer", "doneness", "cooked"]]),
    dict(id="water-tablets", domain="water", q="can I use water purification tablets instead of boiling?",
         pins=["tablets, iodine"]),

    # --- making-intent and synthesis (the robustness class) ---
    dict(id="make-bleach", domain="diy", q="How can you make bleach?", diy=True,
         sources=[("zimgit-medicine", None)], provs=[("zimgit-medicine", None)],
         has=["salt"], has_any=[["battery", "charcoal", "electro"]]),
    dict(id="make-fishing", domain="diy", q="How can I make fishing gear out of common household items?", diy=True,
         sources=[("fm-21-76", None)], provs=[("fm-21-76", "official")], has_any=[["fishhook", "hook"]]),
    dict(id="make-soap", domain="diy", q="How do I make soap from wood ashes?", diy=True,
         has=["lye", "fat"]),
    dict(id="make-filter", domain="diy", q="How do I make a water filter?", diy=True,
         sources=[("appropedia", "water filter")], has_any=[["sand", "charcoal", "cloth"]]),
    dict(id="build-shelter", domain="diy", q="How do I build a shelter in the woods?", diy=True,
         sources=[("atp-3-50-21", None)], provs=[("atp-3-50-21", "official")],
         has_any=[["debris", "lean-to", "ridgepole", "insulat"]], has=["shelter"]),
    dict(id="make-radio", domain="diy", q="Can I make a radio receiver from scratch?", diy=True,
         has_any=[["radio", "receiver"]]),

    # --- colloquial no-verb class (adaptive fusion) ---
    dict(id="lighting-outage", domain="power", q="What can I use for lighting if the power is out?", kw_band="colloquial",
         has_any=[["flashlight", "glow stick", "light"]]),
    dict(id="pv-install", domain="power", q="how do I install a photovoltaic system",
         sources=[("appropedia", "photovoltaic")], provs=[("appropedia", "curated")]),

    # ================= domain batteries =================
    # Retrieval must actually reach the right shelf. Each expected source was probed
    # against the live index before being written; sources_any groups record that
    # several sources legitimately serve the same question.

    # --- dailymed: drug labels (18 sources, ~146k labels) + NHS medicines ---
    dict(id="dm-ibuprofen-max", domain="dailymed", q="what is the maximum daily dose of ibuprofen for an adult",
         sources_any=[["dailymed-rxp1", "dailymed-rxp2", "dailymed-rxp3", "dailymed-rxp4",
                       "dailymed-rxp5", "dailymed-rxp6", "nhs-medicines"]],
         has_any=[["1,200", "1200", "3,200", "3200", "4,800", "4800"]]),
    dict(id="dm-metformin", domain="dailymed", q="what are the side effects of metformin",
         sources_any=[["dailymed-rxp1", "dailymed-rxp2", "nhs-medicines", "mdwiki"]],
         has_any=[["diarrhea", "nausea", "stomach", "upset", "tummy"]]),
    dict(id="dm-dipyridamole", domain="dailymed", q="what is dipyridamole used for and what are its side effects",
         sources_any=[["dailymed-rxp1", "dailymed-rxp2", "nhs-medicines", "mdwiki"]],
         has_any=[["blood", "clot", "platelet", "angina", "chest pain", "stroke"]]),
    dict(id="dm-acetaminophen-label", domain="dailymed",
         q="what does the drug facts label say about the maximum dose of acetaminophen in 24 hours",
         sources_any=[["dailymed-otcp%d" % i for i in range(1, 13)]],
         has=["3,000", "4,000"]),

    # --- marine: Bowditch 2024, nautical charts, sailing, knots ---
    dict(id="mar-tides", domain="marine", q="how do I calculate the tide height and range using Bowditch tables",
         sources_any=[["bowditch-2024-vol1", "bowditch-2024-vol2"]],
         has_any=[["tide", "range", "high water", "low water"]]),
    dict(id="mar-sun-lines", domain="marine", q="what does the Bowditch say about sun lines and azimuth for a morning fix",
         sources_any=[["bowditch-2024-vol1", "bowditch-2024-vol2"]],
         has_any=[["azimuth", "amplitude", "twilight", "sun line", "sight"]]),
    dict(id="mar-almanac", domain="marine", q="how do I read a nautical almanac for sun sights",
         sources_any=[["bowditch-2024-vol1", "bowditch-2024-vol2", "wikisource"]],
         has_any=[["hour angle", "GHA", "declination", "tabulations"]]),
    dict(id="mar-charts", domain="marine", q="how do I read a nautical chart and identify dangers",
         sources_any=[["gut-g", "bowditch-2024-vol1", "bowditch-2024-vol2"]],
         has_any=[["depth", "datum", "shore line", "shoreline", "high-water", "sounded"]]),
    dict(id="mar-row", domain="marine", q="what is the rules of the road for a sailing vessel at night",
         sources_any=[["gut-g", "gut-h", "bowditch-2024-vol1", "bowditch-2024-vol2"]],
         has_any=[["green", "starboard"], ["red", "port"]]),
    dict(id="mar-bowline", domain="marine", q="how do I tie a bowline knot",
         sources_any=[["scoutwiki", "wikibooks", "zimgit-knots"]],
         has_any=[["loop", "overhand"], ["halyard", "waist", "lift", "jam"]]),

    # --- wash: water treatment, sanitation, rainwater, faecal sludge (CAWST/WHO/MSF/CD3WD/EAWAG) ---
    dict(id="wash-chlorine-tank", domain="wash", q="safe chlorination how much bleach to treat water in a storage tank",
         pins=["bleach drops"],
         sources_any=[["cawst-safe-chlorination", "critical-numbers", "cdc-travel", "cd3wd"]],
         has_any=[["drop", "teaspoon", "tsp", "ml"]]),
    dict(id="wash-hwts", domain="wash", q="household water treatment safety training manual",
         sources_any=[["cawst-hwts-2011", "cawst-hwts-trainer-manual-fr", "cawst-safe-chlorination",
                       "who-352532-9789240045064-eng", "who-171753-9789241549240_eng", "cd3wd"]],
                       has_any=[["boil", "filter", "chlorine", "settle", "training", "cloth"]]),
    dict(id="wash-rainwater", domain="wash", q="rainwater harvesting from a roof catchment tank",
         sources_any=[["cawst-rainwater-harvesting", "agrodok-43-rainwater-harvesting-for-domestic-use",
                       "twdb-rainwater-manual", "cd3wd", "appropedia"]],
                       has_any=[["gutter", "downspout", "catchment", "roof"], ["storage", "tank", "first flush", "inert"]]),
    dict(id="wash-sludge", domain="wash", q="faecal sludge treatment and use",
         sources_any=[["cawst-faecal-sludge-management-fr", "cawst-issf-manual-es",
                       "eawag-sanitation-compendium-2", "mdwiki", "wikimed"]],
                       has_any=[["septage", "pit", "septic", "onsite", "co-treat", "sludge"]]),
    dict(id="wash-ecoli", domain="wash", q="water quality testing for E coli",
         sources_any=[["cawst-water-quality-testing-fr", "who-352532-9789240045064-eng",
                       "zimgit-water", "appropedia"]],
                       has_any=[["faecal", "fecal", "indicator", "contamination"], ["test", "method", "culture", "compact"]]),
    dict(id="wash-latrine", domain="wash", q="latrine slab design and construction",
         sources_any=[["cawst-latrine-program-design-es", "cd3wd", "appropedia"]],
         has_any=[["corbel", "span", "ventilated", "dome", "reinforce", "concrete", "slab"]]),

    # --- mesh: Meshtastic docs ---
    dict(id="mesh-node-setup", domain="mesh", q="how do I set up a meshtastic node and what firmware do I flash",
         sources=[("meshtastic-docs", None)],
         has_any=[["flash", "firmware", "client", "app", "android", "ios", "web"]]),
    dict(id="mesh-channels", domain="mesh", q="what is the difference between primary and secondary meshtastic channels",
         sources=[("meshtastic-docs", None)],
         has_any=[["primary", "secondary", "channel", "psk", "key"]]),
    dict(id="mesh-repeater", domain="mesh", q="how do I extend meshtastic range with a repeater or router node",
         sources=[("meshtastic-docs", None)],
         has_any=[["repeater", "router", "relay", "range", "node"]]),

    # --- agri: Agrodok tropics series, CD3WD, FAO/Peace Corps ---
    dict(id="agri-crop-residues", domain="agri", q="how do I compost crop residues for animal feed",
         sources_any=[["agrodok-53-crop-residues-for-animal-feed", "cd3wd", "appropedia"]],
         has_any=[["straw", "feed", "ruminant", "compost", "residues"]]),
    dict(id="agri-fish-preserve", domain="agri", q="how do I preserve fish by smoking or salting",
         sources_any=[["agrodok-12-preservation-of-fish-and-meat", "uaf-smoking-fish", "cd3wd", "zimgit-food"]],
         has_any=[["salt", "salting"], ["smok", "dry", "drying", "osmosis", "antiseptic"]]),
    dict(id="agri-grain", domain="agri", q="how do I store grain to protect it from weevils",
         sources_any=[["agrodok-18-protection-of-stored-grains-and-pulses", "cd3wd", "wikisource"]],
         has_any=[["weevil", "airtight", "shuck", "shell", "hermetic", "container"]]),
    dict(id="agri-brooding", domain="agri", q="how do I brood day-old chicks",
         sources_any=[["agrodok-34-improving-hatching-and-brooding-in-small-scale-poultry-keeping",
                       "fao-small-scale-poultry", "pc-m-poultry", "appropedia"]],
                       has_any=[["brooder", "heat", "lantern"], ["temperature", "warm", "chick"]]),

    # --- repair: Kuphaldt/LIEC, NEETS, iFixit, StackExchange, low-tech/solar ---
    dict(id="rep-ohms", domain="repair", q="how do I calculate Ohm's law for a DC circuit",
         sources_any=[["liec-dc", "liec-experiments", "liec-reference", "milne-opentextbooks", "se-electronics"]],
         has_any=[["voltage", "current", "resistance"], ["I = V", "I=V", "V = I", "V=I", "R = V", "R=V", "IR", "E ="]]),
    dict(id="rep-pwm", domain="repair", q="what is pulse width modulation",
         sources_any=[["ia-neetsmodule12", "ia-neetsmodule20", "se-dsp", "se-electronics", "appropedia"]],
         has_any=[["duty cycle", "duty-cycle", "pulse width", "pulse-width"], ["switch", "average", "modulat"]]),
    dict(id="rep-transistor", domain="repair", q="how does a transistor work",
         sources_any=[["se-electronics", "ia-neetsmodule12", "ia-fundamentalsofelectronics93400a",
                       "liec-semiconductors"]],
                       has_any=[["base", "gate", "emitter", "collector"], ["amplif", "switch"]]),
    dict(id="rep-solder", domain="repair", q="how do I solder a good electrical joint",
         sources_any=[["ifixit", "se-electronics", "ia-fm-5-424-theater-of-operations-electrical-systems-1997",
                       "ia-fm_55_509_1_i_m_e_1994"]],
                       has_any=[["flux", "rosin", "tin"], ["joint", "iron", "melt", "clean"]]),
    dict(id="rep-flat-tire", domain="repair", q="how do I fix a flat bicycle tire",
         sources_any=[["se-bicycles", "wikibooks", "ifixit"]],
         has_any=[["tube", "puncture", "levers"], ["deflate", "inflate", "submerge", "patch", "water"]]),
    dict(id="rep-battery-bank", domain="repair", q="how do I wire a lead-acid battery bank for solar",
         sources_any=[["solar-lowtechmagazine", "doe-hdbk-1084-leadacid", "se-electronics", "se-mechanics"]],
         has_any=[["series"], ["parallel", "capacity", "voltage", "Ah", "amp-hour"]]),

    # --- medical: MedlinePlus, WHO, MSF guidelines, CDC ---
    dict(id="med-dehydration", domain="medical", q="what are the symptoms of dehydration in children",
         pins=["Oral rehydration"],
         sources_any=[["medlineplus", "cd3wd", "who-81170-9789241548373_eng", "wikibooks"]],
         has_any=[["dry mouth", "tears", "wet diaper", "sunken", "fontanelle", "turgor", "urine", "lips"]]),
    dict(id="med-diabetes", domain="medical", q="how is diabetes diagnosed",
         sources_any=[["medlineplus", "se-bio", "wikiversity", "mdwiki"]],
         has_any=[["fasting", "glucose", "A1C", "HbA1c", "tolerance", "mg/dL", "blood sugar"]]),
    dict(id="med-bee-sting", domain="medical", q="what is the treatment for bee sting allergy",
         sources_any=[["medlineplus", "mdwiki", "gut-q"]],
         has_any=[["stinger", "ice", "compress", "antihistamine", "epinephrine", "bee venom", "venom"]]),
    dict(id="med-msf", domain="medical", q="what is the MSF guideline for treatment of acute malnutrition",
         sources_any=[["msf-guideline-800-en", "msf-guideline-170-en", "msf-guideline-339-en",
                       "msf-guideline-449-en", "who-376570-9789240089266-eng"]],
                       has_any=[["therapeutic", "RUTF", "severe acute", "SAM", "MUAC", "feeding", "malnutrition"]]),

    # --- food: cooking, canning, preservation, recipes ---
    dict(id="food-canning", domain="food", q="how do I can tomatoes in a water-bath canner safely",
         sources_any=[["gut-t", "usda-food", "se-cooking"]],
         has_any=[["acid", "botulism"], ["water-bath", "water bath", "canner", "processing", "lemon juice", "vinegar"]]),
    dict(id="food-smoke-fish", domain="food", q="how do I smoke fish over a fire",
         sources_any=[["gut-t", "zimgit-food", "agrodok-12-preservation-of-fish-and-meat",
                       "uaf-smoking-fish", "cd3wd"]],
                       has_any=[["cold smoking", "hot smoking", "cold smoke", "hot smoke"], ["salt", "dry", "drying", "phenol", "cook"]]),
    dict(id="food-sourdough", domain="food", q="how do I make sourdough bread",
         sources_any=[["publicdomainrecipes", "se-cooking", "based-cooking", "trueprepper"]],
         has_any=[["starter"], ["yeast", "feed", "flour", "rise", "dough"]]),
    dict(id="food-roux", domain="food", q="what is a roux used for in cooking",
         sources_any=[["gut-t", "wikibooks", "wikiversity", "se-cooking"]],
         has_any=[["flour"], ["butter", "fat", "oil"], ["thicken", "sauce", "gravy", "béchamel", "bechamel", "soufflé", "souffle"]]),

    # --- plants: wild/medicinal plants, mushrooms, gardenology, WHO medicinal plants ---
    dict(id="plant-mushrooms", domain="plants", q="how do I identify poisonous mushrooms",
         sources_any=[["zimgit-post-disaster", "mdwiki", "se-cooking", "ia-ediblepoisonousm00cook"]],
         has_any=[["identification", "species", "gills", "spore", "poisonous"]]),
    dict(id="plant-aloe", domain="plants", q="what are the medicinal uses of aloe vera",
         sources_any=[["mdwiki", "appropedia", "wikibooks", "who-medplants-vol1", "who-medplants-vol2",
                       "who-medplants-vol3", "who-medplants-vol4"]],
                       has_any=[["gel", "latex"], ["burn", "wound", "skin", "irritation", "frostbite", "sores"]]),
    dict(id="plant-berries", domain="plants", q="how do I tell edible berries from poisonous ones",
         sources_any=[["zimgit-post-disaster", "se-outdoors", "wikibooks", "se-bio"]],
         has_any=[["poison", "colour", "color", "region", "taste", "edible", "rule"]]),
    dict(id="plant-plantain", domain="plants", q="what is plantain good for",
         sources_any=[["gardenology", "gut-r", "gut-q", "wikibooks", "atp-3-50-21"]],
         has_any=[["poultice", "sting", "wound", "burn", "healing", "stings", "leaves"]]),

    # --- weather: FAA weather handbook, WMO cloud atlas, chart reading ---
    dict(id="wea-faa", domain="weather", q="what does the FAA weather handbook say about aviation weather",
         sources=[("faa-h-8083-28b-weather", None)],
         has_any=[["pilot", "flight", "aviation", "NAS", "weather", "handbook"]]),
    dict(id="wea-chart", domain="weather", q="how do I read a surface weather chart",
         sources_any=[["faa-h-8083-28b-weather", "gut-g", "gut-q", "osm-wiki", "wp-top-nopic"]],
         has_any=[["isobar", "pressure", "front", "station model", "highs", "lows", "trough"]]),
    dict(id="wea-clouds", domain="weather", q="how do I read a cloud atlas to predict weather",
         sources_any=[["wmo-407-cloud-atlas-v1", "se-earth", "se-outdoors", "wp-mathematics"]],
         has_any=[["cirrus", "cumulus", "stratus", "genus", "cloud", "classification"]]),
    dict(id="wea-beaufort", domain="weather", q="what does the Beaufort wind scale say",
         sources_any=[["wp-physics", "wikisource", "gut-g"]],
         has_any=[["force", "knot", "wind speed", "1805", "beaufort", "scale"]]),

    # --- military: field manuals, map reading, SALUTE ---
    dict(id="mil-map-salute", domain="military", q="how do I read a military map and what is a SALUTE report",
         sources_any=[["ia-milmanual-fm-3-25.26-map-reading-and-land-navigation",
                       "ia-milmanual-fm.-map-reading-and-land-navigation"]],
                       has_any=[["SALUTE", "size", "activity", "location", "unit", "time", "equipment"], ["marginal", "sheet", "grid", "contour", "navigation"]]),
    dict(id="mil-cold-weather", domain="military", q="how do I keep warm and operate in cold weather",
         xfail="the FM 31-70 cold-weather manual never enters the top-5 for this general phrasing "
               "(ready-gov/CDC/fm-21-76 dominate); needs corpus-side coverage or expansion-on-retry",
         sources_any=[["ia-milmanual-fm-31-70-basic-cold-weather-manual", "ready-gov", "cdc-travel",
                       "fm-21-76", "se-lifehacks"]],
                       has_any=[["C.O.L.D.", "COLD", "clean", "overheating", "layers", "wind", "warm"]]),

    # --- textbooks: OpenStax/CK-12/OST science texts ---
    dict(id="tb-mitosis", domain="textbooks", q="what happens during mitosis",
         sources_any=[["ia-ost-biology-ck_12_biology_007", "ia-ost-biology-ck_12_biology",
                       "wp-molcell", "wikibooks"]],
                       has_any=[["chromosome"], ["nucleus", "daughter", "chromatid", "division", "prophase", "DNA"]]),
    dict(id="tb-water-cycle", domain="textbooks", q="how do I explain the water cycle",
         sources_any=[["ia-ost-biology-ck_12_biology", "wikibooks", "wikiversity", "wp-physics"]],
         has_any=[["evaporation"], ["condensation", "precipitation", "transpiration", "runoff", "vapor", "vapour"]]),
    dict(id="tb-openstax-probe", domain="textbooks", q="what is a derivative in calculus",
         xfail="OpenStax calculus PDFs never enter the top-5 for definitional phrasings "
               "(wikibooks/wp-mathematics/se-math dominate); big-PDF chunking may need heading-aware splits",
         sources=[("openstax-calculus-volume", None)],
         has_any=[["rate of change", "slope", "limit", "tangent", "derivative"]]),

    # --- wiki: Wikipedia/Wikibooks/OSM-wiki/Scoutwiki reference shelf ---
    dict(id="wiki-contour", domain="wiki", q="what do contour lines on a topographic map tell me",
         sources_any=[["wp-geography", "wikibooks", "osm-wiki"]],
         has_any=[["elevation", "altitude"], ["steep", "slope", "spacing", "closely", "cliff", "hill"]]),
    dict(id="wiki-shelter-type", domain="wiki", q="what is the difference between a lean-to and a debris shelter",
         sources_any=[["osm-wiki", "wikibooks", "zimgit-post-disaster"]],
         has_any=[["ridgepole", "stringer", "frame", "pole"], ["debris", "lean-to", "lean to"]]),
    dict(id="wiki-scout-knots", domain="wiki", q="scout knots and what they are used for",
         sources_any=[["gut-h", "wikibooks", "scoutwiki", "zimgit-knots"]],
         has_any=[["sheet bend", "bowline", "clove hitch", "round turn", "taut-line", "knot"]]),

    # --- se: StackExchange shelves (money, computers, math) ---
    dict(id="se-tax", domain="se", q="how do I file a federal tax return",
         sources_any=[["se-money", "se-superuser"]],
         has_any=[["1040", "withhold", "refund", "deduction", "return", "form"]]),
    dict(id="se-cpu-ram", domain="se", q="what is the difference between a CPU and RAM in a computer",
         sources_any=[["se-superuser", "se-electronics"]],
         has_any=[["computat", "executes", "instructions", "processing"], ["memory", "storage", "data", "RAM"]]),
    dict(id="se-algebra", domain="se", q="what is the difference between algebra and precalculus",
         sources_any=[["se-math", "wikibooks"]],
         has_any=[["matrix", "Gaussian", "precalculus", "algebra 2", "course", "linear", "topics"]]),

    # --- known-weak: reported, does not fail the battery ---
    dict(id="generate-power", domain="power", q="How can I generate electricity without fuel?", diy=True,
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
    for group in entry.get("sources_any", []):
        alts = [(alt, None) if isinstance(alt, str) else alt for alt in group]
        if not any(c["source"] == sid and (title is None or title.lower() in (c.get("title") or "").lower())
                   for sid, title in alts for c in chunks):
            tops = ", ".join(f"{c['source']}:{(c.get('title') or '')[:30]}" for c in chunks[:4])
            fails.append(f"expected any of [{', '.join(sid for sid, _ in alts[:5])}]; top: {tops}")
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
    ap.add_argument("--domain", help="run entries of these domains (comma-separated)")
    ap.add_argument("--list-domains", action="store_true", help="show the domain map and exit")
    ap.add_argument("--sample", type=int, default=0, help="run a random subset of N entries")
    ap.add_argument("--only", help="run entries whose id contains this substring")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    if a.list_domains:
        counts = collections.Counter(e.get("domain") or "?" for e in BATTERY)
        core_counts = collections.Counter(e.get("domain") or "?" for e in BATTERY if e["id"] in CORE)
        for d, n in sorted(counts.items(), key=lambda x: (-x[1], x[0])):
            print(f"{d:12s} {n:3d} entries ({core_counts.get(d, 0)} in CORE)")
        print(f"{'TOTAL':12s} {len(BATTERY):3d} entries ({len(CORE)} in CORE)")
        return 0

    entries = [e for e in BATTERY if a.only is None or a.only in e["id"]]
    if a.domain:
        want = {d.strip() for d in a.domain.split(",") if d.strip()}
        entries = [e for e in entries if e.get("domain") in want]
    if not a.all and not a.only and not a.domain:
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
        results.append(dict(id=e["id"], domain=e.get("domain"), status=status, fails=fails,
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