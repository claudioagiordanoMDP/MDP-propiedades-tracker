"""Parseo, normalización y filtrado estricto de propiedades inmobiliarias."""

from __future__ import annotations

import json
import re
import unicodedata
from typing import Any, Dict, List, Optional
from urllib.parse import urljoin

from .html_utils import parse_html_doc

from .config import CRITERIA, EXCLUDED_PROPERTY_TYPES

# Patrones de tipo de propiedad permitidos (ordenados del más específico al más general)
ALLOWED_TYPE_PATTERNS = [
    ("Triplex", re.compile(r"\btriplex\b", re.I)),
    ("Duplex", re.compile(r"\bduplex\b", re.I)),
    ("Chalet", re.compile(r"\bchalet\b", re.I)),
    ("PH", re.compile(r"\b(?:p\.?\s*h\.?|propiedad horizontal)\b", re.I)),
    ("Casa", re.compile(r"\bcasa\b", re.I)),
]

EXCLUDED_TYPE_REGEX = re.compile(
    r"\b(?:" + "|".join(re.escape(t) for t in EXCLUDED_PROPERTY_TYPES) + r")\b",
    re.I,
)

# Precios en dólares (USD, U$S, US$, U$D, Dólares)
USD_PRICE_REGEX = re.compile(
    r"(?:u\$s|u\$d|us\$|usd|dolares?)\s*\.?\s*(\d{2,3}(?:[.,]\d{3})+|\d{5,6})\b",
    re.I,
)
USD_PRICE_AFTER_REGEX = re.compile(
    r"\b(\d{2,3}(?:[.,]\d{3})+|\d{5,6})\s*(?:u\$s|u\$d|us\$|usd|dolares?)\b",
    re.I,
)
ARS_PRICE_REGEX = re.compile(
    r"(?:ars|\$\s*arg|pesos)\s*\.?\s*(\d{2,3}(?:[.,]\d{3})+)", re.I
)

# Dormitorios
BEDROOMS_REGEX = re.compile(
    r"\b(\d{1,2})\s*(?:dormitorios?|dorm\.?|habitaciones?|cuartos?)\b", re.I
)
BEDROOMS_LABEL_REGEX = re.compile(
    r"(?:dormitorios?|dorm\.?|habitaciones?)\s*[:\-]?\s*(\d{1,2})\b", re.I
)

# Cocheras / Garages
NO_GARAGE_REGEX = re.compile(
    r"\b(?:sin\s+cochera|no\s+tiene\s+cochera|sin\s+garage|sin\s+garaje)\b", re.I
)
GARAGE_COUNT_REGEX = re.compile(
    r"\b(\d{1,2})\s*(?:cocheras?|garages?|garajes?|espacios?\s+guardacoches?)\b", re.I
)
GARAGE_LABEL_REGEX = re.compile(
    r"(?:cocheras?|garages?|garajes?)\s*[:\-]?\s*(\d{1,2})\b", re.I
)
GARAGE_PRESENT_REGEX = re.compile(
    r"\b(?:cochera|garage|garaje|entrada\s+de\s+auto|entrada\s+vehicular|guardacoche|trotadora)\b",
    re.I,
)

# Superficie cubierta / construida
BUILT_AREA_PATTERNS = [
    re.compile(
        r"(?:sup\.?\s*cubierta|superficie\s+cubierta|superficie\s+construida|metros\s+cubiertos|metros\s+construidos|m2\s+cubiertos|cubiertos?)\s*[:\-]?\s*(\d{2,4}(?:[.,]\d+)?)\s*(?:m2|m²|mts2|mts)?",
        re.I,
    ),
    re.compile(
        r"\b(\d{2,4}(?:[.,]\d+)?)\s*(?:m2|m²|mts2|mts\.?|metros?)\s*(?:cubiertos?|construidos?|edificados?)\b",
        re.I,
    ),
    re.compile(
        r"(?:superficie\s+total|sup\.?\s*total)\s*[:\-]?\s*(\d{2,4}(?:[.,]\d+)?)\s*(?:m2|m²|mts2|mts)?",
        re.I,
    ),
    re.compile(r"\b(\d{2,4})\s*(?:m2|m²|mts2)\b", re.I),
]

# Patio
NO_PATIO_REGEX = re.compile(r"\b(?:sin\s+patio|no\s+tiene\s+patio)\b", re.I)
PATIO_REGEX = re.compile(r"\b(?:patio|parque\s+propio|jardin\s+trasero)\b", re.I)

# Apto crédito
NO_CREDITO_REGEX = re.compile(
    r"\b(?:no\s+(?:es\s+)?apto\s+(?:para\s+)?credito|sin\s+credito|no\s+acepta\s+credito)\b",
    re.I,
)
APTO_CREDITO_REGEX = re.compile(
    r"\b(?:apto\s+(?:para\s+)?credito(?:\s+hipotecario)?|acepta\s+credito\s+hipotecario|financiable\s+banco)\b",
    re.I,
)

# Operación alquiler (para descartar falsos positivos cuando no es venta)
RENT_ONLY_REGEX = re.compile(
    r"\b(?:alquiler\s+mensual|alquiler\s+anual|alquiler\s+temporario|alquiler\s+24\s+meses|en\s+alquiler)\b",
    re.I,
)
SALE_REGEX = re.compile(r"\b(?:venta|en\s+venta|vende|vendemos)\b", re.I)

# Dueño directo
OWNER_REGEX = re.compile(r"\b(?:dueno\s+directo|dueno\s+vende|particular\s+vende)\b", re.I)

# Otras ciudades (para descartar avisos fuera de Mar del Plata si una inmobiliaria opera en varias ciudades)
OTHER_CITIES_REGEX = re.compile(
    r"\b(?:capital\s+federal|caba|palermo|recoleta|belgrano|pinamar|carilo|villa\s+gesell|miramar|necochea|tandil|balcarce|chapadmalal\s+norte|santa\s+clara\s+del\s+mar|mar\s+chiquita)\b",
    re.I,
)

# Barrios de Mar del Plata excluidos explícitamente por el usuario (incluye todas las variantes de Camet)
_EXCLUDED_ZONES_PATTERN = (
    r"playa\s+serena|chapadmalal|san\s+patricio|san\s+jacinto|"
    r"sierras?\s+de\s+los\s+padres|la\s+florida|faro(?:\s+norte)?|"
    r"(?:los\s+)?acantilados|(?:el\s+)?sosiego|mar\s+de\s+cobo|alfar|"
    r"bosques?\s+(?:de\s+)?peralta\s+ramos|camet"
)
EXCLUDED_NEIGHBORHOODS_REGEX = re.compile(
    rf"\b(?:{_EXCLUDED_ZONES_PATTERN})\b",
    re.I,
)
EXCLUDED_NEIGHBORHOODS_IN_BODY_REGEX = re.compile(
    rf"\b(?:barrio|zona|ubicad[oa]\s+en|en)\s+(?:el\s+|los\s+)?(?:{_EXCLUDED_ZONES_PATTERN})\b",
    re.I,
)

# Estados no disponibles (RESERVADO / VENDIDO / SEÑADO / SUSPENDIDO)
UNAVAILABLE_PRIMARY_REGEX = re.compile(
    r"\b(?:reservad[oa]|vendid[oa]|senad[oa]|suspendid[oa]|no\s+disponible|operacion\s+concretada|retirad[oa]\s+de\s+la\s+venta)\b",
    re.I,
)
# Frases genéricas de menú/pie de página que no indican que ESTA ficha esté vendida
NAV_SOLD_BOILERPLATE_REGEX = re.compile(
    r"\b(?:propiedades|casas|inmuebles|operaciones)\s+vendid[oa]s\b",
    re.I,
)


def strip_accents(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text or "")
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch))


def normalize_text(text: str) -> str:
    clean = strip_accents(text).lower()
    return re.sub(r"\s+", " ", clean).strip()


def _parse_int_number(raw: str) -> Optional[int]:
    digits = re.sub(r"[^\d]", "", raw)
    if not digits:
        return None
    val = int(digits)
    return val


def extract_usd_price(text: str, title: str = "") -> Optional[int]:
    # 1. Si el título ya contiene un precio explícito en USD, ese es el precio real de la ficha
    if title:
        norm_title = normalize_text(title)
        for rx in (USD_PRICE_REGEX, USD_PRICE_AFTER_REGEX):
            m = rx.search(norm_title)
            if m:
                val = _parse_int_number(m.group(1))
                if val and 15000 <= val <= 5000000:
                    return val

    # 2. Caso contrario, tomar el primer precio en USD del cuerpo principal (evitando cards de relacionadas)
    norm = normalize_text(text[:3000])
    for rx in (USD_PRICE_REGEX, USD_PRICE_AFTER_REGEX):
        for m in rx.finditer(norm):
            val = _parse_int_number(m.group(1))
            if val and 15000 <= val <= 5000000:
                return val
    return None


def extract_property_type(title: str, url: str, body_text: str) -> Optional[str]:
    """Detecta tipo de propiedad priorizando título y URL para evitar menciones incidentales."""
    primary = normalize_text(f"{title} {url.replace('-', ' ').replace('/', ' ')}")
    for label, rx in ALLOWED_TYPE_PATTERNS:
        if rx.search(primary):
            return label

    if EXCLUDED_TYPE_REGEX.search(primary):
        return None

    # Fallback: revisar primeros 600 caracteres del cuerpo
    snippet = normalize_text(body_text[:600])
    for label, rx in ALLOWED_TYPE_PATTERNS:
        if rx.search(snippet):
            return label
    return None


def extract_bedrooms(text: str) -> Optional[int]:
    norm = normalize_text(text)
    for rx in (BEDROOMS_REGEX, BEDROOMS_LABEL_REGEX):
        m = rx.search(norm)
        if m:
            val = int(m.group(1))
            if 1 <= val <= 15:
                return val
    return None


def extract_garages(text: str) -> int:
    norm = normalize_text(text)
    if NO_GARAGE_REGEX.search(norm):
        return 0
    for rx in (GARAGE_COUNT_REGEX, GARAGE_LABEL_REGEX):
        m = rx.search(norm)
        if m:
            val = int(m.group(1))
            if 0 <= val <= 10:
                return val
    if GARAGE_PRESENT_REGEX.search(norm):
        return 1
    return 0


def extract_built_area_m2(text: str) -> Optional[int]:
    norm = normalize_text(text)
    for rx in BUILT_AREA_PATTERNS:
        m = rx.search(norm)
        if m:
            raw = m.group(1).replace(",", ".")
            try:
                val = int(round(float(raw)))
                if 20 <= val <= 2000:
                    return val
            except ValueError:
                continue
    return None


def has_patio(text: str) -> bool:
    norm = normalize_text(text)
    if NO_PATIO_REGEX.search(norm):
        return False
    return bool(PATIO_REGEX.search(norm))


def is_apto_credito(text: str) -> bool:
    norm = normalize_text(text)
    if NO_CREDITO_REGEX.search(norm):
        return False
    return bool(APTO_CREDITO_REGEX.search(norm))


def is_sale_operation(title: str, url: str, body_text: str) -> bool:
    primary = normalize_text(f"{title} {url}")
    if RENT_ONLY_REGEX.search(primary) and not SALE_REGEX.search(primary):
        return False
    if SALE_REGEX.search(primary):
        return True
    snippet = normalize_text(body_text[:1000])
    if RENT_ONLY_REGEX.search(snippet) and not SALE_REGEX.search(snippet):
        return False
    return True


def is_unavailable_status(title: str, url: str, body_text: str) -> bool:
    """Detecta si el inmueble figura como RESERVADO, VENDIDO, SEÑADO o no disponible."""
    primary = normalize_text(f"{title} {url.replace('-', ' ').replace('/', ' ')}")
    if UNAVAILABLE_PRIMARY_REGEX.search(primary):
        return True

    # Revisar encabezado / primeros 900 caracteres del cuerpo, limpiando textos genéricos de menú
    snippet = normalize_text(body_text[:900])
    snippet = NAV_SOLD_BOILERPLATE_REGEX.sub(" ", snippet)
    return bool(UNAVAILABLE_PRIMARY_REGEX.search(snippet))


def is_excluded_neighborhood(title: str, address: str, url: str, body_text: str) -> bool:
    """Descarta inmuebles ubicados en barrios excluidos por el usuario."""
    primary = normalize_text(f"{title} {address} {url.replace('-', ' ').replace('/', ' ')}")
    if EXCLUDED_NEIGHBORHOODS_REGEX.search(primary):
        return True
    snippet = normalize_text(body_text[:700])
    return bool(EXCLUDED_NEIGHBORHOODS_IN_BODY_REGEX.search(snippet))


def is_in_mar_del_plata(title: str, address: str, body_text: str) -> bool:
    primary = normalize_text(f"{title} {address}")
    # Si el título o dirección mencionan explícitamente otra ciudad sin mencionar Mar del Plata, descartar
    if OTHER_CITIES_REGEX.search(primary) and "mar del plata" not in primary:
        return False
    combined = normalize_text(f"{title} {address} {body_text[:1200]}")
    if "mar del plata" in combined or "mdp" in combined:
        return True
    if OTHER_CITIES_REGEX.search(combined):
        return False
    return True


def extract_json_ld(doc) -> Dict[str, Any]:
    """Extrae datos útiles de bloques application/ld+json si existen."""
    result: Dict[str, Any] = {}
    for raw in doc.json_ld:
        try:
            data = json.loads(raw)
        except Exception:
            continue
        items = data if isinstance(data, list) else [data]
        for item in items:
            if not isinstance(item, dict):
                continue
            if not result.get("image") and item.get("image"):
                img = item["image"]
                if isinstance(img, list) and img:
                    result["image"] = img[0] if isinstance(img[0], str) else img[0].get("url")
                elif isinstance(img, str):
                    result["image"] = img
                elif isinstance(img, dict):
                    result["image"] = img.get("url")
            if not result.get("address") and isinstance(item.get("address"), dict):
                addr = item["address"]
                parts = [addr.get("streetAddress"), addr.get("addressLocality")]
                joined = ", ".join(p for p in parts if p)
                if joined:
                    result["address"] = joined
            offers = item.get("offers")
            if isinstance(offers, dict) and offers.get("price"):
                curr = str(offers.get("priceCurrency", "")).upper()
                if curr in ("USD", "U$S", "US$"):
                    try:
                        result["price_usd"] = int(float(offers["price"]))
                    except Exception:
                        pass
    return result


def extract_photos(doc, page_url: str, json_ld: Dict[str, Any]) -> List[str]:
    photos: List[str] = []
    seen = set()

    def add(src: Optional[str]) -> None:
        if not src:
            return
        src = src.strip()
        if not src or src.startswith("data:"):
            return
        full = urljoin(page_url, src)
        low = full.lower()
        if any(bad in low for bad in ("logo", "icon", "favicon", "whatsapp", "spinner", "avatar", "banner", "data-fiscal", "datafiscal", "afip", "encabezado")):
            return
        if full not in seen:
            seen.add(full)
            photos.append(full)

    add(json_ld.get("image"))
    for m in doc.meta:
        if m.get("property", "").lower() == "og:image" and m.get("content"):
            add(m["content"])

    for img in doc.images:
        src = img.get("data-src") or img.get("data-lazy-src") or img.get("src")
        if src and any(ext in src.lower() for ext in (".jpg", ".jpeg", ".webp", ".png", "tokkobroker", "xintel", "cloudinary")):
            add(src)
        if len(photos) >= 5:
            break

    return photos[:5]


def extract_address(doc, title: str, json_ld: Dict[str, Any]) -> str:
    if json_ld.get("address"):
        return str(json_ld["address"]).strip()

    if doc.address_candidates:
        return doc.address_candidates[0]

    clean_title = re.sub(r"\s+", " ", title).strip()
    return clean_title[:110] if clean_title else "Mar del Plata"


def parse_property_html(
    url: str,
    html: str,
    agency_name: str,
    agency_ficha_url: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Parsea una ficha HTML y devuelve un dict estructurado si cumple TODOS los criterios."""
    doc = parse_html_doc(html)
    json_ld = extract_json_ld(doc)

    title = (
        " ".join(doc.h1_texts).strip()
        if doc.h1_texts
        else (" ".join(doc.title_texts).strip() if doc.title_texts else "")
    )
    body_text = " ".join(doc.body_chunks)
    full_text = f"{title} {body_text}"

    # 0. Descartar inmuebles RESERVADOS o VENDIDOS
    if CRITERIA.get("exclude_reserved_or_sold", True) and is_unavailable_status(title, url, body_text):
        return None

    # 1. Operación Venta
    if not is_sale_operation(title, url, body_text):
        return None

    # 2. Tipo de propiedad: Casa, Chalet, PH, Dúplex, Tríplex
    prop_type = extract_property_type(title, url, body_text)
    if not prop_type:
        return None

    # 3. Precio en USD entre 70.000 y 140.000
    price_usd = json_ld.get("price_usd") or extract_usd_price(body_text, title=title)
    if not price_usd:
        return None
    if not (CRITERIA["min_price"] <= price_usd <= CRITERIA["max_price"]):
        return None

    # 4. Ubicación en Mar del Plata y fuera de barrios excluidos
    address = extract_address(doc, title, json_ld)
    if not is_in_mar_del_plata(title, address, body_text):
        return None
    if is_excluded_neighborhood(title, address, url, body_text):
        return None

    # 5. Mínimo 2 dormitorios
    bedrooms = extract_bedrooms(full_text)
    if bedrooms is None or bedrooms < CRITERIA["min_bedrooms"]:
        return None

    # 6. Mínimo 1 cochera
    garages = extract_garages(full_text)
    if garages < CRITERIA["min_garages"]:
        return None

    # 7. Mínimo 70 m² construidos
    built_area_m2 = extract_built_area_m2(full_text)
    if built_area_m2 is None or built_area_m2 < CRITERIA["min_built_area_m2"]:
        return None

    # 8. Con patio
    if CRITERIA["requires_patio"] and not has_patio(full_text):
        return None

    # 9. Apto crédito
    if CRITERIA["requires_apto_credito"] and not is_apto_credito(full_text):
        return None

    # Fotos y vendedor (inmobiliaria o dueño)
    photos = extract_photos(doc, url, json_ld)
    seller = "Dueño directo" if OWNER_REGEX.search(normalize_text(full_text)) else agency_name

    return {
        "url": url,
        "title": title[:140] or f"{prop_type} en Mar del Plata",
        "property_type": prop_type,
        "price_usd": price_usd,
        "address": address,
        "bedrooms": bedrooms,
        "garages": garages,
        "built_area_m2": built_area_m2,
        "has_patio": True,
        "apto_credito": True,
        "seller": seller,
        "agency_name": agency_name,
        "agency_ficha_url": agency_ficha_url,
        "photos": photos,
    }
