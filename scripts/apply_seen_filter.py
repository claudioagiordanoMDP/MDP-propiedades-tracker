import json
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote, urlparse

SEEN_FILE = Path("docs/data/seen_properties.json")
PROPS_FILE = Path("docs/data/properties.json")


def normalize_key(url: str) -> str:
    if not url:
        return ""
    raw = str(url).strip()
    parsed = urlparse(raw if "://" in raw else f"https://{raw}")
    host = parsed.netloc.lower().removeprefix("www.")
    path = unquote(parsed.path + (f"?{parsed.query}" if parsed.query else "")).lower().rstrip("/")
    return f"{host}{path}"


def main() -> None:
    if not PROPS_FILE.exists():
        raise SystemExit(f"No existe {PROPS_FILE}")

    seen_payload = (
        json.loads(SEEN_FILE.read_text(encoding="utf-8"))
        if SEEN_FILE.exists()
        else {"exported_at": datetime.now(timezone.utc).isoformat(), "seen_keys": []}
    )
    seen_keys = {normalize_key(k) for k in seen_payload.get("seen_keys", []) if normalize_key(k)}

    props_payload = json.loads(PROPS_FILE.read_text(encoding="utf-8"))
    props = props_payload.get("properties", [])

    new_props = []
    seen_props = []
    for p in props:
        key = normalize_key(p.get("key") or p.get("url") or "")
        p["seen_key"] = key
        p["is_seen"] = key in seen_keys
        if p["is_seen"]:
            seen_props.append(p)
        else:
            new_props.append(p)

    props_payload["new_properties_count"] = len(new_props)
    props_payload["seen_properties_count"] = len(seen_props)
    props_payload["new_properties"] = new_props
    props_payload["seen_properties"] = seen_props

    PROPS_FILE.write_text(json.dumps(props_payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Listo: {len(new_props)} nuevas, {len(seen_props)} vistas.")


if __name__ == "__main__":
    main()
