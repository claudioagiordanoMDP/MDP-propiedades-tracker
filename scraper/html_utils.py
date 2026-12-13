"""Utilidades livianas de parseo HTML usando únicamente la librería estándar de Python."""

from __future__ import annotations

from html.parser import HTMLParser
import re
from typing import Dict, List, Optional, Tuple


class _SimpleHTMLDoc(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.links: List[Tuple[str, str]] = []  # (href, text)
        self.images: List[Dict[str, str]] = []
        self.meta: List[Dict[str, str]] = []
        self.json_ld: List[str] = []
        self.h1_texts: List[str] = []
        self.title_texts: List[str] = []
        self.address_candidates: List[str] = []
        self.body_chunks: List[str] = []

        self._skip_depth = 0
        self._in_title = False
        self._in_h1 = False
        self._in_json_ld = False
        self._in_a = False
        self._cur_href: Optional[str] = None
        self._cur_a_text: List[str] = []
        self._in_addr = False
        self._cur_addr_text: List[str] = []
        self._cur_json_ld: List[str] = []

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}

        if t == "script":
            self._skip_depth += 1
            if "ld+json" in attr_map.get("type", "").lower():
                self._in_json_ld = True
                self._cur_json_ld = []
            return
        if t in ("style", "noscript"):
            self._skip_depth += 1
            return

        if t == "title":
            self._in_title = True
        elif t == "h1":
            self._in_h1 = True
        elif t == "a" and attr_map.get("href"):
            self._in_a = True
            self._cur_href = attr_map["href"].strip()
            self._cur_a_text = []
        elif t == "img":
            self.images.append(attr_map)
        elif t == "meta":
            self.meta.append(attr_map)

        cls = attr_map.get("class", "").lower()
        itemprop = attr_map.get("itemprop", "").lower()
        if itemprop == "streetaddress" or any(
            k in cls for k in ("direccion", "address", "ubicacion", "location", "property-address")
        ):
            self._in_addr = True
            self._cur_addr_text = []

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t == "script":
            if self._in_json_ld:
                raw = "".join(self._cur_json_ld).strip()
                if raw:
                    self.json_ld.append(raw)
                self._in_json_ld = False
                self._cur_json_ld = []
            self._skip_depth = max(0, self._skip_depth - 1)
            return
        if t in ("style", "noscript"):
            self._skip_depth = max(0, self._skip_depth - 1)
            return

        if t == "title":
            self._in_title = False
        elif t == "h1":
            self._in_h1 = False
        elif t == "a" and self._in_a:
            if self._cur_href:
                self.links.append((self._cur_href, " ".join(self._cur_a_text).strip()))
            self._in_a = False
            self._cur_href = None
            self._cur_a_text = []

        if self._in_addr and t in ("div", "span", "p", "h2", "h3", "address", "li"):
            txt = re.sub(r"\s+", " ", " ".join(self._cur_addr_text)).strip()
            if 4 <= len(txt) <= 120:
                self.address_candidates.append(txt)
            self._in_addr = False
            self._cur_addr_text = []

    def handle_data(self, data: str) -> None:
        if self._in_json_ld:
            self._cur_json_ld.append(data)
            return
        if self._skip_depth > 0:
            return
        txt = data.strip()
        if not txt:
            return
        self.body_chunks.append(txt)
        if self._in_title:
            self.title_texts.append(txt)
        if self._in_h1:
            self.h1_texts.append(txt)
        if self._in_a:
            self._cur_a_text.append(txt)
        if self._in_addr:
            self._cur_addr_text.append(txt)


def parse_html_doc(html: str) -> _SimpleHTMLDoc:
    doc = _SimpleHTMLDoc()
    try:
        doc.feed(html or "")
        doc.close()
    except Exception:
        pass
    return doc
