import json

from django.test import RequestFactory, SimpleTestCase

from locations.utils import create_folium_map, generate_storymap


class MapLibreMapTests(SimpleTestCase):
    def test_map_uses_openfreemap_style_and_client_side_maplibre(self):
        map_html = create_folium_map([], [])

        self.assertIn("https://tiles.openfreemap.org/styles/liberty", map_html)
        self.assertIn(
            "https://unpkg.com/maplibre-gl@5.6.2/dist/maplibre-gl.js", map_html
        )
        self.assertIn("www.openstreetmap.org/copyright", map_html)
        self.assertIn("new maplibregl.Map", map_html)
        self.assertNotIn("L.map(", map_html)

    def test_map_includes_route_and_location_data_and_escapes_script_markup(self):
        map_html = create_folium_map(
            [
                {
                    "type": "FeatureCollection",
                    "features": [
                        {
                            "type": "Feature",
                            "geometry": {
                                "type": "LineString",
                                "coordinates": [[-1.0, 51.0], [-0.5, 51.5]],
                            },
                            "properties": {"name": "Route"},
                        }
                    ],
                }
            ],
            [{"st_x": 0, "st_y": 51.5, "name": "Station", "notes": "</script>"}],
        )

        self.assertIn('"line-color": "#c94f1a"', map_html)
        self.assertIn("locations-unclustered", map_html)
        self.assertIn("\\u003c/script>", map_html)

    def test_route_storymap_uses_the_tile_proxy(self):
        storymap = json.loads(
            generate_storymap(
                RequestFactory().get("/", secure=True), "title", "text", []
            )
        )["storymap"]

        self.assertEqual(
            storymap["map_type"],
            "https://testserver/storymaps/proxy_tile/{z}/{x}/{y}/",
        )
