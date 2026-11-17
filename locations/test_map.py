import json
from unittest.mock import patch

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

    def test_map_fits_known_bounds_before_loading_without_animating(self):
        map_html = create_folium_map(
            [],
            [{"st_x": -1.5, "st_y": 52.0, "name": "Station"}],
        )

        fit_bounds = map_html.index("map.fitBounds(data.bounds")
        load_handler = map_html.index('map.on("load"')
        self.assertLess(fit_bounds, load_handler)
        self.assertIn("animate: false", map_html[fit_bounds:load_handler])
        self.assertIn('"bounds": [[-1.5, 52.0], [-1.5, 52.0]]', map_html)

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
            [
                {"st_x": 0, "st_y": 51.5, "name": "Station", "notes": "</script>"},
                {"st_x": 0, "st_y": 51.5, "name": "Nearby station"},
            ],
        )

        self.assertIn('"line-color": "#c94f1a"', map_html)
        self.assertIn("locations-points", map_html)
        self.assertIn("queryRenderedFeatures", map_html)
        self.assertIn("Nearby station", map_html)
        self.assertIn("Map layers", map_html)
        self.assertIn("setLayoutProperty", map_html)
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

    def test_map_does_not_mutate_elr_geojson(self):
        geojson = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "geometry": {
                        "type": "LineString",
                        "coordinates": [[-1.0, 51.0], [-0.5, 51.5]],
                    },
                    "properties": {"name": "Route", "description": "Original"},
                }
            ],
        }
        original_geojson = json.loads(json.dumps(geojson))

        create_folium_map([{"geojson": geojson}], [])

        self.assertEqual(geojson, original_geojson)


class RegionalMapTests(SimpleTestCase):
    def test_regional_map_fetches_locations_and_elrs_within_region_bounds(self):
        from locations import views

        request = RequestFactory().get("/regional_map/test-region/")
        region_bounds = [
            {"west": -2.0, "south": 50.0, "east": 1.0, "north": 54.0}
        ]
        elrs = [
            {
                "id": 1,
                "geojson": json.dumps(
                    {"type": "FeatureCollection", "features": []}
                ),
            }
        ]
        locations = [{"id": 2, "st_x": -1.0, "st_y": 51.0}]

        with (
            patch.object(
                views, "execute_sql", side_effect=[region_bounds, elrs, locations]
            ) as query,
            patch.object(
                views, "create_folium_map", return_value="map"
            ) as create_map,
            patch.object(views, "render", return_value="response") as render,
        ):
            response = views.regional_map(request, "test-region")

        self.assertEqual(response, "response")
        self.assertEqual(query.call_count, 3)
        self.assertIn("locations_ukarea", query.call_args_list[0].args[0])
        self.assertEqual(query.call_args_list[0].args[1], ["test-region"])
        for call in query.call_args_list[1:]:
            self.assertIn("ST_MakeEnvelope", call.args[0])
            self.assertEqual(call.args[1], [-2.0, 50.0, 1.0, 54.0])
        self.assertIn("ST_Intersects", query.call_args_list[1].args[0])
        self.assertIn("ST_Intersects", query.call_args_list[2].args[0])
        self.assertNotIn("SELECT *", query.call_args_list[1].args[0])
        create_map.assert_called_with(
            [{"id": 1, "geojson": {"type": "FeatureCollection", "features": []}}],
            locations,
            timeline=False,
        )
        self.assertEqual(
            render.call_args.args[2],
            {"map": "map", "title": "UK test-region Region"},
        )
        self.assertEqual(render.call_count, 1)
