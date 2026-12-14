"""Descubre inmobiliarias de Mar del Plata con sitio web desde múltiples fuentes.

Fuentes combinadas (deduplicadas por dominio raíz):
1. Directorio estudioinmobiliariopropiedades.com.ar (Mar del Plata)
2. OpenStreetMap (Overpass API: office=estate_agent en Mar del Plata con website)
3. Lista editable local data/extra_agencies.json
4. Preservación de entradas previas en data/agencies.json (evita pérdida ante bloqueos temporales)
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import json
import re
import time
from typing import Dict, List, Optional, Set
from urllib.parse import quote, urljoin, urlparse

from .config import (
    AGENCIES_FILE,
    DATA_DIR,
    DIRECTORY_BASE_URL,
    DIRECTORY_MDP_URL,
    EXTRA_AGENCIES_FILE,
    IGNORED_EXTERNAL_DOMAINS,
    MAX_WORKERS,
)
from .html_utils import parse_html_doc
from .http_client import fetch_text

PLATFORM_PATTERNS = {
    "tokko": re.compile(r"tokkobroker|static\.tokkobroker", re.I),
    "xintel": re.compile(r"xintel|fichas\.xintel|inmoweb|propiedades\.php\?ope=", re.I),
    "sumaprop": re.compile(r"sumaprop|static\.sumaprop", re.I),
    "wordpress": re.compile(r"wp-content|wp-includes", re.I),
    "nextjs": re.compile(r"__NEXT_DATA__|_next/static", re.I),
}

# Bounding box aproximado del Partido de General Pueyrredón / Mar del Plata
MDP_OVERPASS_QUERY = """
[out:json][timeout:25];
(
  node["office"="estate_agent"](-38.18,-57.72,-37.88,-57.48);
  way["office"="estate_agent"](-38.18,-57.72,-37.88,-57.48);
  relation["office"="estate_agent"](-38.18,-57.72,-37.88,-57.48);
);
out center tags;
"""


def normalize_url(url: str) -> str:
    url = url.strip()
    if not url.startswith(("http://", "https://")):
        url = "https://" + url.lstrip("/")
    try:
        parsed = urlparse(url)
        clean_path = parsed.path if parsed.path and parsed.path != "/" else "/"
        return f"{parsed.scheme}://{parsed.netloc.lower()}{clean_path}"
    except Exception:
        return url


def canonical_domain(url: str) -> str:
    try:
        host = urlparse(url).netloc.lower().split(":")[0]
        return host[4:] if host.startswith("www.") else host
    except Exception:
        return url.lower()


def is_valid_agency_website(url: str) -> bool:
    try:
        parsed = urlparse(url)
    except Exception:
        return False
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return False
    host = parsed.netloc.lower().split(":")[0]
    if host in IGNORED_EXTERNAL_DOMAINS:
        return False
    for ignored in IGNORED_EXTERNAL_DOMAINS:
        if host.endswith("." + ignored):
            return False
    return True


def parse_directory_page(html: str) -> tuple[List[str], int]:
    """Extrae URLs de fichas (/ficha/...) y el número máximo de página."""
    doc = parse_html_doc(html)
    ficha_urls: List[str] = []
    seen = set()
    for href, _ in doc.links:
        if href.startswith("/ficha/") and href not in seen:
            seen.add(href)
            ficha_urls.append(urljoin(DIRECTORY_BASE_URL, href))

    max_page = 1
    for m in re.findall(r"\?pag=(\d+)", html):
        max_page = max(max_page, int(m))
    return ficha_urls, max_page


def parse_ficha_page(ficha_url: str, html: str) -> Dict[str, Optional[str]]:
    """Extrae nombre de la inmobiliaria y su sitio web oficial desde una ficha."""
    doc = parse_html_doc(html)
    name = " ".join(doc.h1_texts).strip() if doc.h1_texts else ficha_url.rstrip("/").split("/")[-1]
    name = re.sub(r"\s+", " ", name).strip()

    website = None
    for href, _ in doc.links:
        if href.startswith(("http://", "https://")) and is_valid_agency_website(href):
            website = normalize_url(href)
            break

    return {
        "name": name,
        "ficha_url": ficha_url,
        "website": website,
        "source": "estudioinmobiliariopropiedades",
        "platform": None,
        "has_sitemap": False,
    }


def detect_platform(website: str) -> tuple[str, bool]:
    """Detecta la plataforma web y si cuenta con sitemap.xml."""
    html = fetch_text(website, timeout=8) or ""
    platform = "generic"
    for name, regex in PLATFORM_PATTERNS.items():
        if regex.search(html):
            platform = name
            break

    sitemap_url = website.rstrip("/") + "/sitemap.xml"
    sm = fetch_text(sitemap_url, timeout=6) or ""
    has_sitemap = ("<urlset" in sm) or ("<sitemapindex" in sm)
    if platform == "generic" and has_sitemap:
        platform = "sitemap"
    return platform, has_sitemap


def _fetch_ficha_only(ficha_url: str) -> Optional[Dict]:
    html = fetch_text(ficha_url, timeout=12, prefer_curl=True)
    if not html:
        return None
    return parse_ficha_page(ficha_url, html)


def _discover_from_directory(
    max_pages: Optional[int] = None,
    limit: Optional[int] = None,
    skip_fichas: Optional[Set[str]] = None,
    delay_seconds: float = 0.6,
) -> tuple[List[Dict], int]:
    skip_fichas = skip_fichas or set()
    first_html = fetch_text(DIRECTORY_MDP_URL, timeout=15, prefer_curl=True)
    if not first_html:
        return [], 0

    ficha_urls, detected_pages = parse_directory_page(first_html)
    total_pages = min(detected_pages, max_pages) if max_pages else detected_pages

    for p in range(2, total_pages + 1):
        time.sleep(0.35)
        html = fetch_text(f"{DIRECTORY_MDP_URL}?pag={p}", timeout=15, prefer_curl=True)
        if html:
            more_urls, _ = parse_directory_page(html)
            ficha_urls.extend(more_urls)

    ficha_urls = list(dict.fromkeys(ficha_urls))
    if limit:
        ficha_urls = ficha_urls[:limit]

    pending = [u for u in ficha_urls if u not in skip_fichas]
    agencies: List[Dict] = []

    # Relevamiento secuencial pausado para respetar límites del servidor/Cloudflare
    consecutive_empty = 0
    for idx, url in enumerate(pending, 1):
        res = _fetch_ficha_only(url)
        if res is None:
            consecutive_empty += 1
            # Backoff progresivo ante posible rate-limit
            time.sleep(min(15.0, 3.0 * consecutive_empty))
            res = _fetch_ficha_only(url)
        if res is not None:
            consecutive_empty = 0
            agencies.append(res)
        if idx < len(pending):
            time.sleep(delay_seconds)

    return agencies, len(ficha_urls)


def _discover_from_osm() -> List[Dict]:
    """Consulta OpenStreetMap Overpass API por inmobiliarias en Mar del Plata con sitio web."""
    url = "https://overpass-api.de/api/interpreter?data=" + quote(MDP_OVERPASS_QUERY.strip())
    raw = fetch_text(url, timeout=25)
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except Exception:
        return []

    found: List[Dict] = []
    for el in data.get("elements", []):
        tags = el.get("tags") or {}
        name = (tags.get("name") or "").strip()
        raw_web = (tags.get("website") or tags.get("contact:website") or "").strip()
        if not raw_web:
            continue
        website = normalize_url(raw_web)
        if not is_valid_agency_website(website):
            continue
        found.append(
            {
                "name": name or canonical_domain(website),
                "ficha_url": None,
                "website": website,
                "source": "openstreetmap",
                "platform": None,
                "has_sitemap": False,
            }
        )
    return found


def _load_extra_agencies() -> List[Dict]:
    if not EXTRA_AGENCIES_FILE.exists():
        return []
    try:
        items = json.loads(EXTRA_AGENCIES_FILE.read_text(encoding="utf-8"))
    except Exception:
        return []
    found: List[Dict] = []
    for item in items:
        raw_web = (item.get("website") or "").strip()
        if not raw_web:
            continue
        website = normalize_url(raw_web)
        if not is_valid_agency_website(website):
            continue
        found.append(
            {
                "name": (item.get("name") or canonical_domain(website)).strip(),
                "ficha_url": item.get("ficha_url"),
                "website": website,
                "source": "extra_agencies",
                "platform": None,
                "has_sitemap": False,
            }
        )
    return found


def _load_existing_agencies() -> List[Dict]:
    if not AGENCIES_FILE.exists():
        return []
    try:
        data = json.loads(AGENCIES_FILE.read_text(encoding="utf-8"))
        return data.get("agencies", [])
    except Exception:
        return []


def discover_all_agencies(
    max_pages: Optional[int] = None,
    limit: Optional[int] = None,
    detect_tech: bool = True,
    include_osm: bool = True,
) -> Dict:
    """Releva y combina inmobiliarias de Mar del Plata desde todas las fuentes."""
    existing = _load_existing_agencies()
    known_fichas = {a["ficha_url"] for a in existing if a.get("ficha_url")}
    dir_agencies, total_fichas = _discover_from_directory(
        max_pages=max_pages,
        limit=limit,
        skip_fichas=known_fichas,
    )
    osm_agencies = _discover_from_osm() if include_osm else []
    extra_agencies = _load_extra_agencies()

    # Combinar priorizando el directorio (tiene ficha_url), luego existentes, luego OSM y extras
    by_domain: Dict[str, Dict] = {}
    without_web: List[Dict] = []

    for bucket in (dir_agencies, existing, osm_agencies, extra_agencies):
        for ag in bucket:
            web = ag.get("website")
            if not web or not is_valid_agency_website(web):
                without_web.append(ag)
                continue
            dom = canonical_domain(web)
            if not dom:
                continue
            if dom not in by_domain:
                by_domain[dom] = dict(ag)
            else:
                cur = by_domain[dom]
                if not cur.get("ficha_url") and ag.get("ficha_url"):
                    cur["ficha_url"] = ag["ficha_url"]
                if not cur.get("platform") and ag.get("platform"):
                    cur["platform"] = ag["platform"]
                    cur["has_sitemap"] = ag.get("has_sitemap", False)

    agencies_with_web = list(by_domain.values())

    def _save_payload(items: List[Dict]) -> Dict:
        items.sort(key=lambda a: (a.get("name") or "").lower())
        data = {
            "sources": [
                DIRECTORY_MDP_URL,
                "OpenStreetMap (Mar del Plata)",
                "data/extra_agencies.json",
            ],
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "total_fichas_found": total_fichas,
            "osm_agencies_found": len(osm_agencies),
            "extra_agencies_found": len(extra_agencies),
            "total_agencies": len(items),
            "agencies_with_website": len(items),
            "agencies": items,
        }
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        AGENCIES_FILE.write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        return data

    # Guardar inmediatamente antes de detectar plataformas para no perder lo relevado
    _save_payload(agencies_with_web)

    # Detectar plataforma solo para las que aún no la tienen detectada
    if detect_tech:
        to_detect = [a for a in agencies_with_web if not a.get("platform")]
        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
            fut_map = {pool.submit(detect_platform, a["website"]): a for a in to_detect}
            for fut in as_completed(fut_map):
                ag = fut_map[fut]
                try:
                    platform, has_sitemap = fut.result()
                    ag["platform"] = platform
                    ag["has_sitemap"] = has_sitemap
                except Exception:
                    ag["platform"] = "generic"
                    ag["has_sitemap"] = False

    return _save_payload(agencies_with_web)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Releva inmobiliarias de Mar del Plata con sitio web desde múltiples fuentes"
    )
    parser.add_argument("--max-pages", type=int, default=None, help="Limitar páginas del directorio")
    parser.add_argument("--limit", type=int, default=None, help="Limitar fichas del directorio")
    parser.add_argument("--no-detect", action="store_true", help="Omitir detección de plataforma web")
    parser.add_argument("--no-osm", action="store_true", help="Omitir consulta a OpenStreetMap")
    args = parser.parse_args()

    result = discover_all_agencies(
        max_pages=args.max_pages,
        limit=args.limit,
        detect_tech=not args.no_detect,
        include_osm=not args.no_osm,
    )
    print(
        f"Listo: {result['agencies_with_website']} inmobiliarias únicas con sitio web propio "
        f"(directorio fichas={result['total_fichas_found']}, OSM={result['osm_agencies_found']}, "
        f"extras={result['extra_agencies_found']}) -> {AGENCIES_FILE}"
    )


if __name__ == "__main__":
    main()
