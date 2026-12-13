"""Extractores de URLs candidatas de propiedades por plataforma inmobiliaria."""

from __future__ import annotations

import re
from typing import List, Set
from urllib.parse import urljoin, urlparse

from .html_utils import parse_html_doc

from .config import MAX_CANDIDATE_URLS_PER_AGENCY
from .http_client import fetch_text

POSITIVE_SLUG_REGEX = re.compile(
    r"(?:casa|chalet|duplex|triplex|\bph\b|-ph-|/ph/|propiedad|inmueble|ficha|/p/\d|/propiedades/|venta)",
    re.I,
)
HIGH_PRIORITY_SLUG_REGEX = re.compile(
    r"(?:casa|chalet|duplex|triplex|-ph-|/ph/|ficha|propiedad/\d|/p/\d)", re.I
)
NEGATIVE_SLUG_REGEX = re.compile(
    r"(?:alquiler|temporario|departamento|depto|monoambiente|semipiso|lote|terreno|local-comercial|oficina|galpon|cochera-en|fondo-de-comercio|contacto|nosotros|quienes-somos|tasacion|blog|noticia|privacidad|terminos|login|wp-json|wp-content|feed|\.pdf$|\.jpg$|\.png$|\.webp$|\.xml$)",
    re.I,
)


def _same_domain(url: str, base_host: str) -> bool:
    try:
        host = urlparse(url).netloc.lower()
        return host == base_host or host.endswith("." + base_host) or base_host.endswith("." + host)
    except Exception:
        return False


def _score_candidate(url: str) -> int:
    low = url.lower()
    if NEGATIVE_SLUG_REGEX.search(low):
        return -10
    score = 0
    if HIGH_PRIORITY_SLUG_REGEX.search(low):
        score += 5
    if POSITIVE_SLUG_REGEX.search(low):
        score += 2
    if any(k in low for k in ("venta", "credito", "patio", "cochera", "mar-del-plata")):
        score += 2
    # Descartar la home pelada
    path = urlparse(url).path.strip("/")
    if not path:
        return -10
    return score


def _extract_links_from_html(html: str, base_url: str, base_host: str) -> List[str]:
    doc = parse_html_doc(html)
    found: List[str] = []
    seen: Set[str] = set()
    for href, _ in doc.links:
        if not href or href.startswith(("#", "javascript:", "mailto:", "tel:")):
            continue
        full = urljoin(base_url, href).split("#")[0]
        if full in seen or not full.startswith(("http://", "https://")):
            continue
        if not _same_domain(full, base_host):
            continue
        seen.add(full)
        if _score_candidate(full) > 0:
            found.append(full)
    return found


def _extract_from_sitemap(website: str, base_host: str) -> List[str]:
    sitemap_url = website.rstrip("/") + "/sitemap.xml"
    xml = fetch_text(sitemap_url, timeout=8)
    if not xml:
        return []

    locs = re.findall(r"<loc>\s*(https?://[^<\s]+)\s*</loc>", xml, re.I)
    # Si es un sitemapindex, revisar hasta 2 sub-sitemaps relevantes
    if "<sitemapindex" in xml.lower():
        sub_maps = [
            u
            for u in locs
            if any(k in u.lower() for k in ("prop", "inmueble", "listing", "post", "page", "ficha"))
        ] or locs[:2]
        locs = []
        for sm in sub_maps[:2]:
            sub_xml = fetch_text(sm, timeout=8)
            if sub_xml:
                locs.extend(re.findall(r"<loc>\s*(https?://[^<\s]+)\s*</loc>", sub_xml, re.I))

    scored = []
    for u in dict.fromkeys(locs):
        if not _same_domain(u, base_host):
            continue
        sc = _score_candidate(u)
        if sc > 0:
            scored.append((sc, u))
    scored.sort(key=lambda x: x[0], reverse=True)
    return [u for _, u in scored[:MAX_CANDIDATE_URLS_PER_AGENCY]]


def _extract_tokko(website: str, base_host: str) -> List[str]:
    base = website.rstrip("/")
    listing_paths = ["/Venta", "/Casas", "/PH", "/Duplex", "/Propiedades", "/"]
    candidates: List[str] = []
    seen: Set[str] = set()
    for path in listing_paths:
        url = base + path
        html = fetch_text(url, timeout=10)
        if not html:
            continue
        for link in _extract_links_from_html(html, url, base_host):
            if link not in seen and link.rstrip("/") != url.rstrip("/"):
                seen.add(link)
                candidates.append(link)
        if len(candidates) >= MAX_CANDIDATE_URLS_PER_AGENCY:
            break
    candidates.sort(key=_score_candidate, reverse=True)
    return candidates[:MAX_CANDIDATE_URLS_PER_AGENCY]


def _extract_xintel(website: str, base_host: str) -> List[str]:
    base = website.rstrip("/")
    listing_urls = [
        f"{base}/propiedades.php?ope=V&p=0",
        f"{base}/propiedades.php?ope=V&p=1",
        f"{base}/",
    ]
    candidates: List[str] = []
    seen: Set[str] = set()
    for url in listing_urls:
        html = fetch_text(url, timeout=10)
        if not html:
            continue
        for link in _extract_links_from_html(html, url, base_host):
            if link not in seen:
                seen.add(link)
                candidates.append(link)
        if len(candidates) >= MAX_CANDIDATE_URLS_PER_AGENCY:
            break
    candidates.sort(key=_score_candidate, reverse=True)
    return candidates[:MAX_CANDIDATE_URLS_PER_AGENCY]


def _extract_generic(website: str, base_host: str) -> List[str]:
    base = website.rstrip("/")
    candidates: List[str] = []
    seen: Set[str] = set()

    for path in ("/", "/venta", "/propiedades", "/casas"):
        url = base + path
        html = fetch_text(url, timeout=10)
        if not html:
            continue
        for link in _extract_links_from_html(html, url, base_host):
            if link not in seen:
                seen.add(link)
                candidates.append(link)
        if len(candidates) >= MAX_CANDIDATE_URLS_PER_AGENCY:
            break

    candidates.sort(key=_score_candidate, reverse=True)
    return candidates[:MAX_CANDIDATE_URLS_PER_AGENCY]


def collect_candidate_urls(agency: dict) -> List[str]:
    """Obtiene URLs candidatas de propiedades para una inmobiliaria según su plataforma."""
    website = agency.get("website")
    if not website:
        return []
    base_host = urlparse(website).netloc.lower()
    platform = (agency.get("platform") or "generic").lower()
    has_sitemap = bool(agency.get("has_sitemap"))

    urls: List[str] = []
    if has_sitemap or platform == "sitemap":
        urls = _extract_from_sitemap(website, base_host)

    if not urls:
        if platform == "tokko":
            urls = _extract_tokko(website, base_host)
        elif platform == "xintel":
            urls = _extract_xintel(website, base_host)
        else:
            urls = _extract_generic(website, base_host)

    return urls[:MAX_CANDIDATE_URLS_PER_AGENCY]
