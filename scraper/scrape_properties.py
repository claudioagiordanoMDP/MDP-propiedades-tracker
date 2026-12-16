"""Recolector horario concurrente de propiedades en Mar del Plata."""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
import json
from typing import Any, Dict, List, Optional, Tuple

from .config import (
    AGENCIES_FILE,
    CACHE_FILE,
    CACHE_TTL_HOURS,
    CRITERIA,
    DATA_DIR,
    DIRECTORY_MDP_URL,
    DOCS_DATA_DIR,
    EXTRA_AGENCIES_FILE,
    MAX_WORKERS,
    PROPERTIES_OUTPUT_FILE,
    STATUS_OUTPUT_FILE,
)
from .discover_agencies import canonical_domain, discover_all_agencies, is_valid_agency_website, normalize_url
from .extractors import collect_candidate_urls
from .http_client import fetch_text
from .parsers import parse_property_html


def _load_json(path, default):
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return default
    return default


CACHE_VERSION = 4


def _is_cache_fresh(entry: Dict[str, Any], now: datetime) -> bool:
    if entry.get("v") != CACHE_VERSION:
        return False
    ts = entry.get("checked_at")
    if not ts:
        return False
    try:
        dt = datetime.fromisoformat(ts)
        return (now - dt) < timedelta(hours=CACHE_TTL_HOURS)
    except Exception:
        return False


def _scrape_single_agency(
    agency: Dict[str, Any],
    cache: Dict[str, Any],
    now: datetime,
    max_urls_per_agency: Optional[int] = None,
) -> Tuple[Dict[str, Any], List[Dict[str, Any]], Dict[str, Any]]:
    """Inspecciona una inmobiliaria y devuelve (status_row, matches, cache_updates)."""
    name = agency.get("name", "Inmobiliaria")
    website = agency.get("website")
    ficha_url = agency.get("ficha_url")

    if not website:
        return (
            {"name": name, "website": None, "status": "no_website", "checked": 0, "matches": 0},
            [],
            {},
        )

    candidates = collect_candidate_urls(agency)
    if max_urls_per_agency:
        candidates = candidates[:max_urls_per_agency]

    if not candidates:
        return (
            {
                "name": name,
                "website": website,
                "platform": agency.get("platform"),
                "status": "no_candidates",
                "checked": 0,
                "matches": 0,
            },
            [],
            {},
        )

    matches: List[Dict[str, Any]] = []
    cache_updates: Dict[str, Any] = {}
    checked = 0

    for url in candidates:
        cached = cache.get(url)
        if cached and _is_cache_fresh(cached, now):
            checked += 1
            if cached.get("match"):
                matches.append(cached["match"])
            continue

        html = fetch_text(url, timeout=10)
        checked += 1
        if not html:
            cache_updates[url] = {"v": CACHE_VERSION, "checked_at": now.isoformat(), "match": None}
            continue

        parsed = parse_property_html(url, html, name, ficha_url)
        cache_updates[url] = {"v": CACHE_VERSION, "checked_at": now.isoformat(), "match": parsed}
        if parsed:
            matches.append(parsed)

    return (
        {
            "name": name,
            "website": website,
            "platform": agency.get("platform"),
            "status": "ok",
            "checked": checked,
            "matches": len(matches),
        },
        matches,
        cache_updates,
    )


def run_scrape(
    max_agencies: Optional[int] = None,
    max_urls_per_agency: Optional[int] = None,
    refresh_agencies: bool = False,
) -> Dict[str, Any]:
    """Ejecuta una corrida completa de actualización horaria."""
    now = datetime.now(timezone.utc)

    if refresh_agencies or not AGENCIES_FILE.exists():
        agencies_data = discover_all_agencies()
    else:
        agencies_data = _load_json(AGENCIES_FILE, {})

    all_agencies: List[Dict[str, Any]] = list(agencies_data.get("agencies", []))

    # Fusionar automáticamente cualquier inmobiliaria agregada manualmente en data/extra_agencies.json
    extra_items = _load_json(EXTRA_AGENCIES_FILE, [])
    if isinstance(extra_items, list):
        known_domains = {
            canonical_domain(a["website"])
            for a in all_agencies
            if a.get("website")
        }
        for item in extra_items:
            if not isinstance(item, dict):
                continue
            raw_web = (item.get("website") or "").strip()
            if not raw_web:
                continue
            web = normalize_url(raw_web)
            if not is_valid_agency_website(web):
                continue
            dom = canonical_domain(web)
            if dom and dom not in known_domains:
                known_domains.add(dom)
                all_agencies.append(
                    {
                        "name": (item.get("name") or dom).strip(),
                        "ficha_url": item.get("ficha_url"),
                        "website": web,
                        "source": "extra_agencies",
                        "platform": "generic",
                        "has_sitemap": True,
                    }
                )

    agencies_with_web = [a for a in all_agencies if a.get("website")]
    target_agencies = agencies_with_web[:max_agencies] if max_agencies else agencies_with_web

    cache: Dict[str, Any] = _load_json(CACHE_FILE, {})
    prev_output = _load_json(PROPERTIES_OUTPUT_FILE, {})
    prev_first_seen = {
        p["url"]: p.get("first_seen_at")
        for p in prev_output.get("properties", [])
        if p.get("url")
    }

    status_rows: List[Dict[str, Any]] = []
    raw_matches: List[Dict[str, Any]] = []
    new_cache_entries: Dict[str, Any] = {}

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        futures = [
            pool.submit(_scrape_single_agency, ag, cache, now, max_urls_per_agency)
            for ag in target_agencies
        ]
        for fut in as_completed(futures):
            try:
                st, matches, c_upd = fut.result()
                status_rows.append(st)
                raw_matches.extend(matches)
                new_cache_entries.update(c_upd)
            except Exception:
                continue

    # Actualizar y podar caché vieja
    cache.update(new_cache_entries)
    pruned_cache = {k: v for k, v in cache.items() if _is_cache_fresh(v, now)}
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    CACHE_FILE.write_text(json.dumps(pruned_cache, ensure_ascii=False), encoding="utf-8")

    # Deduplicar por URL y por (precio, dirección normalizada)
    deduped: List[Dict[str, Any]] = []
    seen_urls = set()
    seen_sig = set()
    for prop in raw_matches:
        url = prop["url"]
        sig = (prop.get("price_usd"), (prop.get("address") or "").lower().strip())
        if url in seen_urls or sig in seen_sig:
            continue
        seen_urls.add(url)
        seen_sig.add(sig)
        prop["first_seen_at"] = prev_first_seen.get(url) or now.isoformat()
        deduped.append(prop)

    deduped.sort(key=lambda p: (p.get("price_usd", 0), p.get("agency_name", "")))

    ok_agencies = sum(1 for r in status_rows if r.get("status") == "ok")
    total_pages_checked = sum(r.get("checked", 0) for r in status_rows)

    output_payload = {
        "updated_at": now.isoformat(),
        "source_directory": DIRECTORY_MDP_URL,
        "criteria": CRITERIA,
        "stats": {
            "directory_agencies_total": len(all_agencies),
            "agencies_with_website": len(agencies_with_web),
            "agencies_scanned": len(target_agencies),
            "agencies_responded": ok_agencies,
            "property_pages_checked": total_pages_checked,
            "matches_found": len(deduped),
        },
        "properties": deduped,
    }

    DOCS_DATA_DIR.mkdir(parents=True, exist_ok=True)
    PROPERTIES_OUTPUT_FILE.write_text(
        json.dumps(output_payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    STATUS_OUTPUT_FILE.write_text(
        json.dumps(
            {
                "updated_at": now.isoformat(),
                "summary": output_payload["stats"],
                "agencies": sorted(status_rows, key=lambda x: x["name"].lower()),
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    return output_payload


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Recolector horario de propiedades en venta en Mar del Plata"
    )
    parser.add_argument("--max-agencies", type=int, default=None, help="Limitar cantidad de inmobiliarias")
    parser.add_argument("--max-urls", type=int, default=None, help="Limitar URLs por inmobiliaria")
    parser.add_argument(
        "--refresh-agencies",
        action="store_true",
        help="Re-relevar el directorio de estudioinmobiliariopropiedades.com.ar antes de buscar",
    )
    args = parser.parse_args()

    result = run_scrape(
        max_agencies=args.max_agencies,
        max_urls_per_agency=args.max_urls,
        refresh_agencies=args.refresh_agencies,
    )
    st = result["stats"]
    print(
        f"Corrida finalizada: {st['matches_found']} propiedades cumplen los criterios "
        f"({st['property_pages_checked']} fichas analizadas en {st['agencies_responded']}/{st['agencies_scanned']} inmobiliarias)."
    )


if __name__ == "__main__":
    main()
