"""Descubre todas las inmobiliarias de Mar del Plata en estudioinmobiliariopropiedades.com.ar."""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import json
import re
from typing import Dict, List, Optional
from urllib.parse import urljoin, urlparse

from .html_utils import parse_html_doc

from .config import (
    AGENCIES_FILE,
    DATA_DIR,
    DIRECTORY_BASE_URL,
    DIRECTORY_MDP_URL,
    IGNORED_EXTERNAL_DOMAINS,
    MAX_WORKERS,
)
from .http_client import fetch_text

PLATFORM_PATTERNS = {
    "tokko": re.compile(r"tokkobroker|static\.tokkobroker", re.I),
    "xintel": re.compile(r"xintel|fichas\.xintel|inmoweb|propiedades\.php\?ope=", re.I),
    "sumaprop": re.compile(r"sumaprop|static\.sumaprop", re.I),
    "wordpress": re.compile(r"wp-content|wp-includes", re.I),
    "nextjs": re.compile(r"__NEXT_DATA__|_next/static", re.I),
}


def normalize_url(url: str) -> str:
    url = url.strip()
    if not url.startswith(("http://", "https://")):
        url = "https://" + url.lstrip("/")
    parsed = urlparse(url)
    clean_path = parsed.path if parsed.path and parsed.path != "/" else "/"
    return f"{parsed.scheme}://{parsed.netloc.lower()}{clean_path}"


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
        "platform": None,
        "has_sitemap": False,
    }


def detect_platform(website: str) -> tuple[str, bool]:
    """Detecta la plataforma web y si cuenta con sitemap.xml."""
    html = fetch_text(website, timeout=10) or ""
    platform = "generic"
    for name, regex in PLATFORM_PATTERNS.items():
        if regex.search(html):
            platform = name
            break

    sitemap_url = website.rstrip("/") + "/sitemap.xml"
    sm = fetch_text(sitemap_url, timeout=8) or ""
    has_sitemap = ("<urlset" in sm) or ("<sitemapindex" in sm)
    if platform == "generic" and has_sitemap:
        platform = "sitemap"
    return platform, has_sitemap


def inspect_ficha_and_platform(ficha_url: str, detect_tech: bool = True) -> Optional[Dict]:
    html = fetch_text(ficha_url, timeout=12, prefer_curl=True)
    if not html:
        return None
    agency = parse_ficha_page(ficha_url, html)
    if agency["website"] and detect_tech:
        platform, has_sitemap = detect_platform(agency["website"])
        agency["platform"] = platform
        agency["has_sitemap"] = has_sitemap
    return agency


def discover_all_agencies(
    max_pages: Optional[int] = None,
    limit: Optional[int] = None,
    detect_tech: bool = True,
) -> Dict:
    """Releva las inmobiliarias de Mar del Plata del directorio."""
    first_html = fetch_text(DIRECTORY_MDP_URL, timeout=15, prefer_curl=True)
    if not first_html:
        raise RuntimeError(f"No se pudo acceder a {DIRECTORY_MDP_URL}")

    ficha_urls, detected_pages = parse_directory_page(first_html)
    total_pages = min(detected_pages, max_pages) if max_pages else detected_pages

    if total_pages > 1:
        page_urls = [f"{DIRECTORY_MDP_URL}?pag={p}" for p in range(2, total_pages + 1)]
        with ThreadPoolExecutor(max_workers=min(8, MAX_WORKERS)) as pool:
            futures = {
                pool.submit(fetch_text, u, 15, None, True): u for u in page_urls
            }
            for fut in as_completed(futures):
                html = fut.result()
                if html:
                    more_urls, _ = parse_directory_page(html)
                    ficha_urls.extend(more_urls)

    # Deduplicar manteniendo orden
    ficha_urls = list(dict.fromkeys(ficha_urls))
    if limit:
        ficha_urls = ficha_urls[:limit]

    agencies: List[Dict] = []
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        futures = [
            pool.submit(inspect_ficha_and_platform, url, detect_tech)
            for url in ficha_urls
        ]
        for fut in as_completed(futures):
            result = fut.result()
            if result:
                agencies.append(result)

    # Deduplicar por sitio web si dos fichas apuntan al mismo dominio, preservando las que no tienen web
    agencies.sort(key=lambda a: a["name"].lower())
    seen_domains = set()
    unique_agencies = []
    for ag in agencies:
        if ag["website"]:
            dom = urlparse(ag["website"]).netloc.lower()
            if dom in seen_domains:
                continue
            seen_domains.add(dom)
        unique_agencies.append(ag)

    with_website = [a for a in unique_agencies if a["website"]]
    payload = {
        "source": DIRECTORY_MDP_URL,
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "total_fichas_found": len(ficha_urls),
        "total_agencies": len(unique_agencies),
        "agencies_with_website": len(with_website),
        "agencies": unique_agencies,
    }

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    AGENCIES_FILE.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return payload


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Releva inmobiliarias de Mar del Plata en estudioinmobiliariopropiedades.com.ar"
    )
    parser.add_argument("--max-pages", type=int, default=None, help="Limitar cantidad de páginas del directorio")
    parser.add_argument("--limit", type=int, default=None, help="Limitar cantidad total de fichas a inspeccionar")
    parser.add_argument("--no-detect", action="store_true", help="Omitir detección de plataforma web")
    args = parser.parse_args()

    result = discover_all_agencies(
        max_pages=args.max_pages,
        limit=args.limit,
        detect_tech=not args.no_detect,
    )
    print(
        f"Listo: {result['total_agencies']} inmobiliarias relevadas "
        f"({result['agencies_with_website']} con sitio web propio) -> {AGENCIES_FILE}"
    )


if __name__ == "__main__":
    main()
