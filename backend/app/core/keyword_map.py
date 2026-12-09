"""Keyword + topic map from crawled page text (pure Python TF-IDF over n-grams, no LLM)."""

from __future__ import annotations

from collections import Counter, defaultdict
import math
import re
from typing import Any

MAX_BODY_TOKENS = 3000
TOP_SITE_KEYWORDS = 40
TOP_PAGE_KEYWORDS = 5
MAX_TOPICS = 8
MAX_PAGES_LISTED = 10
FIELD_WEIGHTS = {"title": 3.0, "h1": 3.0, "meta": 2.0, "h2": 2.0, "body": 1.0}
SEARCH_VOLUME_NOTE = (
    "Search volume not connected. Planned: Google Search Console (own site) / optional DataForSEO."
)

STOPWORDS = frozenset(
    """
    a about above after again against all also am an and any are aren as at be because been before
    being below between both but by can cannot could did do does doing don down during each either
    else etc even ever every few for from further get gets got had has have having he her here hers
    herself him himself his how however i if in into is isn it its itself just let lets like make
    makes many may me might more most much must my myself no nor not now of off on once one only or
    other our ours ourselves out over own per please same she should so some such than that the
    their theirs them themselves then there these they this those through to too under until up
    upon us use used using very via want was we well were what when where which while who whom why
    will with within without would yes yet you your yours yourself yourselves s t ll ve re d m
    new best top great good get need needs way ways help helps also one two three four five
    """.split()
)
WEB_WORDS = frozenset(
    """
    home menu click read more privacy policy cookie cookies copyright rights reserved login log
    sign signup register cart checkout account search skip content main navigation nav toggle
    close open next previous prev back page pages view views share tweet follow subscribe
    newsletter email terms conditions sitemap powered website site link links learn know
    """.split()
)
ALL_STOP = STOPWORDS | WEB_WORDS
ADDRESS_NOISE = frozenset(
    """
    road rd street st floor near opposite opp sector plot no number lane marg nagar colony block
    building tower suite unit india phase main cross level ground first second third fourth
    """.split()
)

_TOKEN_RE = re.compile(r"[a-z0-9]+(?:'[a-z]+)?")
_SEGMENT_SPLIT_RE = re.compile(r"[\n\r.!?;:|•·()\[\]{}\"“”/\\,–—]+")


def _singular(token: str) -> str:
    if len(token) > 4 and token.endswith(("sses", "xes", "ches", "shes", "zes")):
        return token[:-2]
    if len(token) > 4 and token.endswith("ies"):
        return token[:-3] + "y"
    if len(token) > 3 and token.endswith("s") and not token.endswith(("ss", "us", "is")):
        return token[:-1]
    return token


def _segments(text: str) -> list[list[str]]:
    out: list[list[str]] = []
    for seg in _SEGMENT_SPLIT_RE.split(text.lower()):
        toks = [t.replace("'", "") for t in _TOKEN_RE.findall(seg)]
        if toks:
            out.append(toks)
    return out


def _valid(gram: tuple[str, ...]) -> bool:
    first, last = gram[0], gram[-1]
    if first in ALL_STOP or last in ALL_STOP:
        return False
    if first.isdigit() or last.isdigit():
        return False
    if len(gram) == 1 and (len(first) < 3 or first.isdigit()):
        return False
    if any(len(t) > 30 for t in gram):
        return False
    return True


def _grams(segments: list[list[str]], token_budget: int | None = None) -> Counter[tuple[str, ...]]:
    counts: Counter[tuple[str, ...]] = Counter()
    used = 0
    for toks in segments:
        if token_budget is not None:
            if used >= token_budget:
                break
            toks = toks[: token_budget - used]
            used += len(toks)
        n_toks = len(toks)
        for n in (1, 2, 3):
            for i in range(n_toks - n + 1):
                gram = tuple(toks[i : i + n])
                if _valid(gram):
                    counts[gram] += 1
    return counts


def _key(gram: tuple[str, ...]) -> str:
    return " ".join(_singular(t) for t in gram)


def _page_fields(page: dict[str, Any]) -> dict[str, str]:
    headings = page.get("headings") or {}
    return {
        "title": page.get("title") or "",
        "h1": "\n".join(headings.get("h1", []) or []),
        "meta": page.get("meta_description") or "",
        "h2": "\n".join((headings.get("h2", []) or []) + (headings.get("h3", []) or [])),
        "body": page.get("main_text") or page.get("page_text") or "",
    }


def _place_tokens(addresses: list[str]) -> set[str]:
    tokens: set[str] = set()
    for addr in addresses:
        for tok in _TOKEN_RE.findall(addr.lower()):
            tok = tok.replace("'", "")
            if len(tok) >= 4 and not tok.isdigit() and tok not in ALL_STOP and tok not in ADDRESS_NOISE:
                tokens.add(tok)
    return tokens


def build_keyword_map(
    pages: list[dict[str, Any]],
    *,
    place_names: list[str] | None = None,
) -> dict[str, Any]:
    """pages: [{"page_id","url","title","meta_description","headings":{h1:[..]..},"main_text","page_text"}]."""
    n_pages = len(pages)
    surface: dict[str, Counter[str]] = defaultdict(Counter)
    page_tf: list[dict[str, float]] = []
    page_found: list[dict[str, set[str]]] = []
    df: Counter[str] = Counter()
    title_h1_keys: list[set[str]] = []
    both_keys: list[set[str]] = []

    for page in pages:
        fields = _page_fields(page)
        weighted: dict[str, float] = defaultdict(float)
        found_in: dict[str, set[str]] = defaultdict(set)
        th_keys: set[str] = set()
        field_keys: dict[str, set[str]] = {"title": set(), "h1": set()}
        for field, text in fields.items():
            if not text:
                continue
            budget = MAX_BODY_TOKENS if field == "body" else None
            for gram, cnt in _grams(_segments(text), budget).items():
                key = _key(gram)
                weighted[key] += FIELD_WEIGHTS[field] * cnt
                found_in[key].add(field)
                surface[key][" ".join(gram)] += cnt
                if field in ("title", "h1"):
                    th_keys.add(key)
                    field_keys[field].add(key)
        tf = {k: 1.0 + math.log(v) for k, v in weighted.items() if v > 0}
        for k in tf:
            df[k] += 1
        page_tf.append(tf)
        page_found.append(found_in)
        title_h1_keys.append(th_keys)
        both_keys.append(field_keys["title"] & field_keys["h1"])

    idf = {k: math.log((n_pages + 1) / (d + 1)) + 1.0 for k, d in df.items()}

    def _display(key: str) -> str:
        return surface[key].most_common(1)[0][0] if surface.get(key) else key

    site_score: Counter[str] = Counter()
    pages_for_key: dict[str, list[int]] = defaultdict(list)
    found_for_key: dict[str, set[str]] = defaultdict(set)
    page_scores: list[dict[str, float]] = []
    for idx, tf in enumerate(page_tf):
        scores: dict[str, float] = {}
        for key, tfv in tf.items():
            if df[key] == 1 and key not in title_h1_keys[idx]:
                continue
            val = tfv * idf[key]
            scores[key] = val
            site_score[key] += val
            pages_for_key[key].append(idx)
            found_for_key[key].update(page_found[idx][key])
        page_scores.append(scores)

    # Drop a phrase when a longer phrase that contains it covers exactly the same pages and scores higher.
    ranked = [k for k, _ in site_score.most_common(TOP_SITE_KEYWORDS * 4)]
    pageset = {k: frozenset(pages_for_key[k]) for k in ranked}
    kept: list[str] = []
    for key in ranked:
        tokens = key.split()
        redundant = False
        for other in ranked:
            if other == key or len(other.split()) <= len(tokens):
                continue
            if f" {key} " in f" {other} " and pageset[other] == pageset[key] and site_score[other] >= site_score[key] * 0.6:
                redundant = True
                break
        if not redundant:
            kept.append(key)
        if len(kept) >= TOP_SITE_KEYWORDS:
            break

    max_score = max((site_score[k] for k in kept), default=1.0) or 1.0
    order = ["title", "h1", "h2", "meta", "body"]
    site_keywords = [
        {
            "phrase": _display(k),
            "key": k,
            "score": round(100.0 * site_score[k] / max_score, 1),
            "pages_count": len(pages_for_key[k]),
            "pages": [pages[i]["url"] for i in pages_for_key[k][:MAX_PAGES_LISTED]],
            "found_in": [f for f in order if f in found_for_key[k]],
            "search_volume": None,
        }
        for k in kept
    ]

    page_keywords: list[dict[str, Any]] = []
    primary_by_key: dict[str, list[str]] = defaultdict(list)
    for idx, scores in enumerate(page_scores):
        top = sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))[:TOP_PAGE_KEYWORDS]
        primary = None
        # Prefer longer title/H1 phrases ("dental implants" over "implants").
        # A phrase in BOTH the title and the H1 is the clearest target; otherwise either one.
        pool = both_keys[idx] if any(k in scores for k in both_keys[idx]) else title_h1_keys[idx]
        candidates = [
            (val * (1.0 + 0.6 * (len(key.split()) - 1)), key)
            for key, val in scores.items()
            if key in pool
        ]
        if candidates:
            primary = sorted(candidates, key=lambda t: (-t[0], t[1]))[0][1]
        url = pages[idx]["url"]
        if primary:
            primary_by_key[primary].append(url)
        page_keywords.append(
            {
                "url": url,
                "title": pages[idx].get("title"),
                "keywords": [
                    {"phrase": _display(k), "score": round(v, 2), "search_volume": None} for k, v in top
                ],
                "primary_keyword": _display(primary) if primary else None,
            }
        )

    # Topic clusters: greedy grouping by shared non-stop tokens or overlapping pages.
    places_for_clusters = _place_tokens(place_names or [])
    clusters: list[dict[str, Any]] = []
    for k in kept:
        toks = {t for t in k.split() if t not in ALL_STOP and t not in places_for_clusters}
        pset = pageset.get(k, frozenset())
        best = None
        for cl in clusters:
            if toks and toks & cl["tokens"]:
                best = cl
                break
        if best is None:
            if len(clusters) >= MAX_TOPICS:
                continue
            best = {"name": _display(k), "keys": [], "tokens": set(), "pages": frozenset()}
            clusters.append(best)
        best["keys"].append(k)
        best["tokens"] |= toks
        best["pages"] = best["pages"] | pset
    topics = [
        {
            "name": cl["name"],
            "keywords": [_display(k) for k in cl["keys"]],
            "pages_count": len(cl["pages"]),
            "pages": [pages[i]["url"] for i in sorted(cl["pages"])[:MAX_PAGES_LISTED]],
        }
        for cl in clusters
    ]

    places = _place_tokens(place_names or [])
    local_terms: list[dict[str, Any]] = []
    if places:
        seen: set[str] = set()
        for k in sorted(site_score, key=lambda x: -site_score[x]):
            toks = set(k.split())
            hit = toks & places
            if hit and k not in seen:
                seen.add(k)
                local_terms.append(
                    {"phrase": _display(k), "place": sorted(hit)[0], "pages_count": len(pages_for_key[k])}
                )
            if len(local_terms) >= 15:
                break

    cannibalisation = [
        {"keyword": _display(k), "pages": urls}
        for k, urls in sorted(primary_by_key.items(), key=lambda kv: (-len(kv[1]), kv[0]))
        if len(urls) >= 2
    ]

    return {
        "site_keywords": site_keywords,
        "page_keywords": page_keywords,
        "topics": topics,
        "local_terms": local_terms,
        "cannibalisation": cannibalisation,
        "pages_analyzed": n_pages,
        "search_volume_connected": False,
        "search_volume_note": SEARCH_VOLUME_NOTE,
    }
