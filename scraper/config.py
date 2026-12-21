"""Configuración centralizada de criterios de búsqueda y scraping para Mar del Plata."""

from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
DOCS_DATA_DIR = BASE_DIR / "docs" / "data"

AGENCIES_FILE = DATA_DIR / "agencies.json"
EXTRA_AGENCIES_FILE = DATA_DIR / "extra_agencies.json"
CACHE_FILE = DATA_DIR / "cache.json"
PROPERTIES_OUTPUT_FILE = DOCS_DATA_DIR / "properties.json"
STATUS_OUTPUT_FILE = DOCS_DATA_DIR / "status.json"

DIRECTORY_BASE_URL = "https://estudioinmobiliariopropiedades.com.ar"
DIRECTORY_MDP_URL = f"{DIRECTORY_BASE_URL}/buenos-aires/mar-del-plata/inmobiliarias/"

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/130.0.0.0 Safari/537.36"
)

# Criterios exactos definidos por el usuario
CRITERIA = {
    "operation": "venta",
    "property_types": ["casa", "chalet", "ph", "duplex", "triplex"],
    "currency": "USD",
    "min_price": 90000,
    "max_price": 160000,
    "city": "Mar del Plata",
    "excluded_neighborhoods": [
        "Playa Serena",
        "Chapadmalal",
        "San Patricio",
        "San Jacinto",
        "Sierra de los Padres",
        "La Florida",
        "Faro",
        "Los Acantilados",
        "El Sosiego",
        "Mar de Cobo",
        "Alfar",
        "Bosque Peralta Ramos",
        "Camet",
    ],
    "min_bedrooms": 2,
    "min_garages": 1,
    "min_built_area_m2": 70,
    "requires_patio": True,
    "requires_apto_credito": True,
    "exclude_reserved_or_sold": True,
}

# Tipos excluidos explícitamente
EXCLUDED_PROPERTY_TYPES = [
    "departamento",
    "depto",
    "dto",
    "monoambiente",
    "lote",
    "terreno",
    "local",
    "oficina",
    "galpon",
    "campo",
    "cochera",
    "fondo de comercio",
    "deposito",
    "hotel",
    "edificio",
]

# Dominios sociales o no propios que NO representan la web de una inmobiliaria
IGNORED_EXTERNAL_DOMAINS = {
    "estudioinmobiliariopropiedades.com.ar",
    "www.estudioinmobiliariopropiedades.com.ar",
    "facebook.com",
    "www.facebook.com",
    "m.facebook.com",
    "instagram.com",
    "www.instagram.com",
    "twitter.com",
    "x.com",
    "linkedin.com",
    "www.linkedin.com",
    "youtube.com",
    "www.youtube.com",
    "tiktok.com",
    "www.tiktok.com",
    "wa.me",
    "api.whatsapp.com",
    "web.whatsapp.com",
    "google.com",
    "www.google.com",
    "maps.google.com",
    "search.google.com",
    "goo.gl",
    "maps.app.goo.gl",
    "g.page",
    "linktr.ee",
    "schema.org",
}

# Parámetros de red y concurrencia para corridas horarias confiables (cientos de inmobiliarias)
REQUEST_TIMEOUT_SECONDS = 10
MAX_WORKERS = 24
MAX_CANDIDATE_URLS_PER_AGENCY = 18
CACHE_TTL_HOURS = 12
