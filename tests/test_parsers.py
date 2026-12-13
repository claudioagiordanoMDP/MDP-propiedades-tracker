"""Pruebas unitarias del motor de parseo y filtrado estricto."""

import unittest

from scraper.parsers import parse_property_html


def _make_html(
    title: str,
    body: str,
    image: str = "https://example.com/foto1.jpg",
    address: str = "Av. Constitución 4200, Mar del Plata",
) -> str:
    return f"""
    <!DOCTYPE html>
    <html lang="es">
    <head>
      <title>{title}</title>
      <meta property="og:image" content="{image}" />
    </head>
    <body>
      <h1>{title}</h1>
      <div class="direccion">{address}</div>
      <main>{body}</main>
    </body>
    </html>
    """


class TestPropertyParser(unittest.TestCase):
    def test_accepts_valid_house_matching_all_criteria(self):
        html = _make_html(
            title="Chalet en Venta 3 ambientes en Mar del Plata",
            body=(
                "Hermoso chalet en venta. Precio: U$S 115.000. "
                "Cuenta con 2 dormitorios, 1 cochera cubierta, 95 m2 cubiertos, "
                "amplio patio con parrilla. Apto crédito hipotecario."
            ),
        )
        res = parse_property_html(
            "https://inmo.com.ar/chalet-venta-123",
            html,
            "Inmobiliaria Ejemplo",
            "https://estudioinmobiliariopropiedades.com.ar/ficha/ejemplo/",
        )
        self.assertIsNotNone(res)
        self.assertEqual(res["property_type"], "Chalet")
        self.assertEqual(res["price_usd"], 115000)
        self.assertEqual(res["bedrooms"], 2)
        self.assertEqual(res["garages"], 1)
        self.assertEqual(res["built_area_m2"], 95)
        self.assertTrue(res["has_patio"])
        self.assertTrue(res["apto_credito"])
        self.assertEqual(res["seller"], "Inmobiliaria Ejemplo")
        self.assertEqual(res["photos"], ["https://example.com/foto1.jpg"])

    def test_rejects_price_out_of_range(self):
        low = _make_html(
            title="PH en venta",
            body="USD 65.000. 2 dormitorios, cochera, 80 m2 cubiertos, patio, apto crédito.",
        )
        high = _make_html(
            title="Casa en venta",
            body="USD 155.000. 3 dormitorios, cochera, 120 m2 cubiertos, patio, apto crédito.",
        )
        self.assertIsNone(parse_property_html("https://inmo.com/1", low, "Inmo"))
        self.assertIsNone(parse_property_html("https://inmo.com/2", high, "Inmo"))

    def test_rejects_excluded_type_apartment(self):
        html = _make_html(
            title="Departamento 3 ambientes en venta",
            body="USD 110.000. 2 dormitorios, cochera, 78 m2 cubiertos, patio interno, apto crédito.",
        )
        self.assertIsNone(parse_property_html("https://inmo.com/depto-1", html, "Inmo"))

    def test_rejects_negative_apto_credito_or_no_patio_or_no_garage(self):
        no_cred = _make_html(
            title="Duplex en venta",
            body="USD 120.000. 2 dormitorios, 1 cochera, 85 m2 cubiertos, patio. No apto crédito.",
        )
        no_patio = _make_html(
            title="Duplex en venta",
            body="USD 120.000. 2 dormitorios, 1 cochera, 85 m2 cubiertos, sin patio. Apto crédito.",
        )
        no_garage = _make_html(
            title="Casa en venta",
            body="USD 120.000. 2 dormitorios, sin cochera, 85 m2 cubiertos, patio. Apto crédito.",
        )
        self.assertIsNone(parse_property_html("https://inmo.com/3", no_cred, "Inmo"))
        self.assertIsNone(parse_property_html("https://inmo.com/4", no_patio, "Inmo"))
        self.assertIsNone(parse_property_html("https://inmo.com/5", no_garage, "Inmo"))

    def test_rejects_small_area_or_single_bedroom(self):
        small = _make_html(
            title="PH en venta",
            body="USD 95.000. 2 dormitorios, cochera, 62 m2 cubiertos, patio, apto crédito.",
        )
        one_bed = _make_html(
            title="Casa en venta",
            body="USD 95.000. 1 dormitorio, cochera, 80 m2 cubiertos, patio, apto crédito.",
        )
        self.assertIsNone(parse_property_html("https://inmo.com/6", small, "Inmo"))
        self.assertIsNone(parse_property_html("https://inmo.com/7", one_bed, "Inmo"))

    def test_detects_direct_owner(self):
        html = _make_html(
            title="Triplex en venta Mar del Plata",
            body="Dueño directo vende. USD 135.000. 3 dormitorios, garage, 110 m2 construidos, patio, apto crédito.",
        )
        res = parse_property_html("https://inmo.com/triplex-1", html, "Inmo X")
        self.assertIsNotNone(res)
        self.assertEqual(res["property_type"], "Triplex")
        self.assertEqual(res["seller"], "Dueño directo")

    def test_rejects_other_city_in_address_and_sidebar_price_spoof(self):
        balcarce = _make_html(
            title="Casa en venta",
            address="Calle 7 984 - Balcarce",
            body="USD 105.000. 2 dormitorios, cochera, 90 m2 cubiertos, patio, apto crédito. Inmobiliaria Mar del Plata.",
        )
        sidebar_price = _make_html(
            title="Casa en Venta USD 179.900 Mar del Plata",
            body="2 dormitorios, cochera, 120 m2 cubiertos, patio, apto crédito. Propiedades relacionadas: PH USD 110.000.",
        )
        self.assertIsNone(parse_property_html("https://inmo.com/balc", balcarce, "Inmo"))
        self.assertIsNone(parse_property_html("https://inmo.com/side", sidebar_price, "Inmo"))


if __name__ == "__main__":
    unittest.main()
