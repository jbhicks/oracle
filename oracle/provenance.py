"""Source provenance classification: which class of evidence backs each source?

Classes (surfaced in prompt labels and the UI; VERIFIED critical-numbers stays above all):
  official    government, military or intergovernmental publications (US gov, WHO, FAO, Army)
  curated     maintained NGO or educational references (Practical Action, Agromisa, ECHO,
              OpenStax, CK-12, iFixit guides, university extension services)
  heritage    pre-1927 practical books: sound methods, dated materials
  encyclopedic wiki projects (Wikipedia and sisters, OSM wiki)
  community   Q&A sites and forums (Stack Exchange family)
Sources of genuinely mixed or unknown provenance (zimgit scrapes, bare CC works) stay
unlabeled rather than mislabeled.

python -m oracle.provenance [--apply] [--dry]
"""
from __future__ import annotations

import csv
import re
import sys
from pathlib import Path

CLASSES = ("official", "curated", "heritage", "encyclopedic", "community")

# explicit per-source-id calls that the general rules cannot make honestly
OVERRIDES = {
    # zimit scrapes of mixed document collections: leave unlabeled (unknown provenance)
    # cd3wd aggregates vetted development documents (ECHO, Peace Corps, UN agency manuals)
    "cd3wd": "curated",
    # independent edited magazine, not a community free-for-all
    "kiwix-solar.lowtechmagazine": "curated",
    # the project's own maintained documentation site, bundled from meshtastic/meshtastic
    "meshtastic-docs": "curated",
}

_OFFICIAL_DOMAINS = (
    ".gov", ".mil", "govinfo.gov", "who.int", "fao.org", "unhcr.org", "un.org",
    "europa.eu", "nasa.gov", "armypubs.army.mil",
)
_OFFICIAL_ANY = ("govinfo", "ready.gov", "cdc.", "epa.", "fema", "who.int", "fao.org",
                 "peacecorps.gov", "energy.gov", "ntia.gov", "army.mil", "dtic.mil", "nga.mil")
_CURATED_ANY = ("appropedia", "practicalaction", "agromisa", "echonet", "cawst", "openstax",
                "openstax.org", "ck12", "ck-12", "connexions", "ifixit", "energypedia",
                "msf.org", "medicalguidelines.msf", "ifas.ufl.edu", "seedalliance",
                "lowtechmagazine", "practicalactionpublishing", "globalsecurity", "ibiblio.org",
                "hesperian", "newint.org")
_ENCYCLOPEDIC_ANY = ("wikipedia", "wikisource", "wikibooks", "wikivoyage", "wikiversity",
                     "wiktionary", "wikimed", "vikidia", "osm", "wikipedia.org")
_COMMUNITY_ANY = ("stackexchange", "stackoverflow", "superuser", "askubuntu", "serverfault",
                  "discord", "reddit", "forum")
_HERITAGE_ANY = ("gutenberg", "archive.org/details")   # archive.org alone is NOT heritage

_OFFICIAL_LICENSE = ("us gov", "u.s. gov", "government", "who free")
_HERITAGE_LICENSE = ("pre-1927", "pre1927", "public domain")
_CURATED_LICENSE = ("practical action", "agromisa", "peace corps", "university extension",
                    "ck-12", "connexions", "openstax", "openstax", "msf", "who free download")


def classify(sid: str = "", url: str = "", license_: str = "", name: str = "") -> str | None:
    """Best class for one source, or None when provenance is honestly unknown."""
    for pref, cls in OVERRIDES.items():
        if sid == pref or sid.startswith(pref + "-"):
            return cls
    # id-prefix shortcuts for the big families
    if re.match(r"^se[-_]", sid):
        return "community"
    if re.match(r"^(wp[-_]|wik)", sid):
        return "encyclopedic"
    if re.match(r"^(fm[-_]?\d|atp[-_]?\d|tc[-_]?\d|navedtra|who[-_]\d|fao[-_]|cdc[-_]|usda[-_]|"
                r"ready[-_]gov|fema[-_]|army|navy)", sid) or "milmanual" in sid:
        return "official"
    # a ZIM mirror's manifest url points at kiwix; the publisher identity lives in id + name
    blob = f"{sid} {name}".lower()
    if any(k in blob for k in ("wikipedia", "wikisource", "wikibooks", "wikivoyage", "wikiversity",
                               "wiktionary", "wikimed", "vikidia", "osm-wiki", "osmwiki")):
        return "encyclopedic"
    if any(k in blob for k in ("stackexchange", "stackoverflow", "superuser", "askubuntu")):
        return "community"
    if any(k in blob for k in _CURATED_ANY):
        return "curated"
    if "gutenberg" in blob:
        return "heritage"
    if any(k in blob for k in ("ready.gov", "cdc", "fema", "epa", "usda", "govinfo", "dtic",
                                "nga.mil", "energy.gov", "ntia")):
        return "official"
    # the license is what the publisher says it is
    lic = (license_ or "").lower()
    if any(k in lic for k in _OFFICIAL_LICENSE):
        return "official"
    if "pre-1927" in lic or "pre1927" in lic or lic == "public domain":
        return "heritage"
    if any(k in lic for k in _CURATED_LICENSE):
        return "curated"
    # then the publisher domain
    m = re.match(r"https?://([^/]+)", (url or "").lower())
    host = (m.group(1) if m else "")
    if any(host.endswith(d) for d in _OFFICIAL_DOMAINS) or any(k in host for k in _OFFICIAL_ANY):
        return "official"
    if any(k in host for k in _CURATED_ANY):
        return "curated"
    if any(k in host for k in _COMMUNITY_ANY):
        return "community"
    if any(k in host for k in _ENCYCLOPEDIC_ANY):
        return "encyclopedic"
    if "gutenberg" in host:
        return "heritage"
    if any(k in blob for k in ("farmers' bulletin", "department of agriculture")):
        return "official"
    return None


def manifest_rows():
    from . import config

    rows = {}
    for f in (config.REPO / "manifest" / "sources.csv", config.REPO / "manifest" / "books.csv",
              config.HOME / "local" / "extra_sources.csv"):
        if f.exists():
            with open(f, newline="", encoding="utf-8") as fh:
                for r in csv.DictReader(fh):
                    rows[Path(r["filename"]).name] = r
    return rows


def main():
    ap = sys.argv[1:]
    apply_ = "--apply" in ap
    dry = "--dry" in ap
    from . import config
    from .store import Store

    man = manifest_rows()
    st = Store(readonly=True)
    rows = st.db.execute("SELECT id, file FROM sources ORDER BY id").fetchall()
    counts: dict[str, int] = {}
    updates = []
    for sid, file in rows:
        r = man.get(Path(file or "").name) or {}
        prov = classify(sid=sid, url=r.get("url") or "", license_=r.get("license") or "",
                        name=r.get("name") or "")
        # fall back to the file name as a weak name signal for unmanifested sources
        if prov is None and file:
            prov = classify(sid=sid, name=Path(file).stem)
        counts[prov or "unlabeled"] = counts.get(prov or "unlabeled", 0) + 1
        updates.append((prov, sid))
    print(f"{len(rows)} sources classified:")
    for k in sorted(counts, key=counts.get, reverse=True):
        print(f"  {counts[k]:5d}  {k}")
    if dry:
        for prov, sid in updates[:40]:
            print(f"  {prov or '-':13s} {sid}")
        return 0
    if apply_:
        st.db.executemany("UPDATE sources SET prov=? WHERE id=?", updates)
        st.db.commit()
        print(f"applied prov to {len(updates)} sources")
    return 0


if __name__ == "__main__":
    sys.exit(main())
