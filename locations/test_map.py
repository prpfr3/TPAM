import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.contrib.auth.models import AnonymousUser
from django.http import HttpResponse
from django.test import RequestFactory, SimpleTestCase
from django.template.loader import render_to_string

from TPAM.middleware import LoginRequiredMiddleware
from locations.utils import create_folium_map, generate_storymap


class MapLibreMapTests(SimpleTestCase):
    def read_map_js(self):
        js_path = Path(__file__).parent / "static" / "locations" / "maplibre_map.js"
        return js_path.read_text(encoding="utf-8")

    def read_map_css(self):
        css_path = Path(__file__).parent / "static" / "locations" / "maplibre_map.css"
        return css_path.read_text(encoding="utf-8")

    def test_map_uses_openfreemap_style_and_client_side_maplibre(self):
        map_html = create_folium_map([], [])
        map_js = self.read_map_js()

        self.assertIn("https://tiles.openfreemap.org/styles/liberty", map_js)
        self.assertIn(
            "https://unpkg.com/maplibre-gl@5.6.2/dist/maplibre-gl.js", map_html
        )
        self.assertIn('src="/static/locations/maplibre_map.js"', map_html)
        self.assertIn('type="application/json"', map_html)
        self.assertIn('data-map-width="1500px"', map_html)
        self.assertIn('data-map-height="650px"', map_html)
        self.assertNotIn("<style>", map_html)
        self.assertNotIn("<script>\n", map_html)
        self.assertNotIn('style="', map_html)
        self.assertIn('dataset.mapWidth', map_js)
        self.assertIn('dataset.mapHeight', map_js)
        self.assertIn("new maplibregl.Map", map_js)
        self.assertIn("attributionControl: true", map_js)
        self.assertIn("JSON.parse(dataElement.textContent)", map_js)
        self.assertIn("currentScript.dataset.mapDataUrl", map_js)
        self.assertIn('fetch(dataUrl, {cache: "no-store"})', map_js)
        self.assertNotIn("new maplibregl.AttributionControl", map_js)
        self.assertNotIn("L.map(", map_js)

    def test_map_fits_known_bounds_before_loading_without_animating(self):
        map_html = create_folium_map(
            [],
            [{"st_x": -1.5, "st_y": 52.0, "name": "Station"}],
        )
        map_js = self.read_map_js()

        fit_bounds = map_js.index("map.fitBounds(data.bounds")
        load_handler = map_js.index('map.on("load"')
        self.assertLess(fit_bounds, load_handler)
        self.assertIn("animate: false", map_js[fit_bounds:load_handler])
        self.assertIn('"bounds": [[-1.5, 52.0], [-1.5, 52.0]]', map_html)

    def test_initial_center_overrides_bounds_when_provided(self):
        map_html = create_folium_map(
            [],
            [{"st_x": -1.5, "st_y": 52.0, "name": "Station"}],
            initial_center=(-1.8, 51.07),
            initial_zoom=6,
        )
        map_js = self.read_map_js()

        self.assertIn('"initial_center": [-1.8, 51.07]', map_html)
        self.assertIn('"initial_zoom": 6', map_html)
        self.assertIn("center: data.initial_center ||", map_js)
        self.assertIn("zoom: data.initial_zoom || 13", map_js)
        self.assertIn("if (data.bounds && !data.initial_center)", map_js)

    def test_map_renders_base_location_photo_tiles(self):
        map_html = create_folium_map(
            [],
            [],
            base_location={
                "name": "Station",
                "photo_urls": ["https://example.com/photo-one.jpg"],
            },
        )
        map_js = self.read_map_js()
        map_css = self.read_map_css()

        self.assertIn(
            '"base_location_photos": ["https://example.com/photo-one.jpg"]',
            map_html,
        )
        self.assertIn(
            'photoStrip.setAttribute("aria-label", ariaLabel)', map_js
        )
        self.assertIn('"Base location photos"', map_js)
        self.assertIn(
            "width: 216px;", map_css
        )
        self.assertIn("height: 144px;", map_css)
        self.assertIn("margin: 4px 4px 0 0;", map_css)
        self.assertIn("background-size: 120% auto;", map_css)
        self.assertIn("border-radius: 20px 20px 0 0;", map_css)
        self.assertIn("overflow: hidden;", map_css)
        self.assertIn(
            "box-shadow: inset 0 0 58px -8px rgb(0, 0, 0);", map_css
        )
        self.assertIn("height: 160px;", map_css)
        self.assertIn("clear: both;", map_css)
        self.assertIn("display: block;", map_css)
        self.assertIn("photoUrls.length * 220", map_js)
        self.assertIn("background-color: rgba(0, 0, 0, 0.6);", map_css)
        self.assertIn('document.createElement("dialog")', map_js)
        self.assertIn('photoLightbox.showModal()', map_js)
        self.assertIn('photoLightbox.close()', map_js)
        self.assertIn('buyItLink.textContent = "Buy It"', map_js)
        self.assertIn("southern-railways-archive.com/product/", map_js)
        self.assertIn("photoIdMatch[1] + photoIdMatch[2]", map_js)
        self.assertIn('tile.addEventListener("click"', map_js)
        self.assertNotIn('tile.target = "_blank"', map_js)

    def test_location_details_open_in_styled_click_popups_without_tooltips(self):
        map_html = create_folium_map(
            [],
            [{"st_x": -1.0, "st_y": 51.0, "name": "Station", "notes": "Notes"}],
        )
        map_js = self.read_map_js()
        map_css = self.read_map_css()

        self.assertIn('map.on("click", "locations-points"', map_js)
        self.assertIn('map.on("click", "base-location-point"', map_js)
        self.assertIn('className: "location-popup"', map_js)
        self.assertIn("border: 2px solid #0e5323;", map_css)
        self.assertIn("width: max-content;", map_css)
        self.assertNotIn("tooltip_html", map_js)
        self.assertNotIn("showTooltip", map_js)
        self.assertNotIn('map.on("mouseenter", "locations-points"', map_js)
        self.assertNotIn('map.on("mouseenter", "base-location-point"', map_js)

    def test_location_name_link_opens_details_dialog_with_external_links(self):
        map_html = create_folium_map(
            [],
            [
                {
                    "id": 42,
                    "name": "Station",
                    "wikiname": "Station wiki name",
                    "wikislug": "Station",
                    "disused_stations_slug": "station/index.shtml",
                    "opened": "1900-01-01",
                    "closed": "",
                    "notes": "Location notes",
                    "st_x": -1.0,
                    "st_y": 51.0,
                    "postcode": "AB1 2CD",
                    "nls_url": "https://maps.nls.uk/1900",
                    "nls_url_1944_1973": "https://maps.nls.uk/1944",
                }
            ],
            location_details_on_click=True,
        )
        map_js = self.read_map_js()

        self.assertIn("location-details-link", map_html)
        self.assertIn('"location_details": {"42":', map_html)
        self.assertIn('openLocationDetails(link.getAttribute("data-location-id"))', map_js)
        self.assertIn("locationDetailsDialog.showModal()", map_js)
        self.assertIn("notes.textContent = details.notes", map_js)
        self.assertIn("encodeURIComponent(details.wikislug)", map_js)
        self.assertIn("details.disused_stations_slug", map_js)
        self.assertIn('"NLS Map 1900 Series"', map_js)
        self.assertIn('"NLS Map 1944-1973 Series"', map_js)

    def test_map_can_highlight_and_center_on_clicked_locations(self):
        map_html = create_folium_map(
            [],
            [
                {
                    "id": 42,
                    "st_x": -1.0,
                    "st_y": 51.0,
                    "name": "Station",
                    "photo_urls": ["https://example.com/location-photo.jpg"],
                }
            ],
            highlight_locations_on_click=True,
        )
        map_js = self.read_map_js()

        self.assertIn('"highlight_locations_on_click": true', map_html)
        self.assertIn('"id": 42', map_html)
        self.assertIn(
            '"location_photos": {"42": ["https://example.com/location-photo.jpg"]}',
            map_html,
        )
        self.assertIn('locationsSource.promoteId = "id"', map_js)
        self.assertIn('["feature-state", "selected"]', map_js)
        self.assertIn('"#D55E00"', map_js)
        self.assertIn('"#0072B2"', map_js)
        self.assertIn('"circle-radius": data.highlight_locations_on_click', map_js)
        self.assertIn('"circle-stroke-width": data.highlight_locations_on_click', map_js)
        self.assertIn('map.easeTo({', map_js)
        self.assertIn('center: selectedFeature.geometry.coordinates', map_js)
        self.assertIn(
            'data.location_photos[String(selectedFeature.id)] || []', map_js
        )
        self.assertIn('"Location photos"', map_js)
        self.assertIn("Array.isArray(photoUrls)", map_js)
        click_handler = map_js[map_js.index('map.on("click", "locations-points"'):]
        self.assertLess(
            click_handler.index(".addTo(map);"),
            click_handler.index("renderPhotoGallery(", click_handler.index(".addTo(map);")),
        )

    def test_brmsra_photo_reference_number_is_converted_to_archive_url(self):
        from locations.views import _brmsra_photo_url

        self.assertEqual(
            _brmsra_photo_url("051462"),
            "https://www.bluebell-railway-museum.co.uk/archive/photos2/051/462.jpg",
        )

    def test_nls_map_urls_match_location_page_urls(self):
        from locations.views import _nls_map_urls

        self.assertEqual(
            _nls_map_urls(51.0, -1.0),
            (
                "https://maps.nls.uk/geo/explore/print/"
                "#zoom=17&lat=51.0&lon=-1.0&layers=168&b=5",
                "https://maps.nls.uk/geo/explore/print/"
                "#zoom=17&lat=51.0&lon=-1.0&layers=173&b=5",
            ),
        )
        self.assertEqual(_nls_map_urls(None, None), (None, None))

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
        map_js = self.read_map_js()

        self.assertIn('"line-color": "#c94f1a"', map_js)
        self.assertIn("locations-points", map_js)
        self.assertIn("queryRenderedFeatures", map_js)
        self.assertIn("Nearby station", map_html)
        self.assertIn('layerControlButton.textContent = "Layers"', map_js)
        map_css = self.read_map_css()
        self.assertIn("font-weight: bold;", map_css)
        self.assertIn("background-color: #0d6efd;", map_css)
        self.assertNotIn('layerControlTitle.textContent = "Map layers"', map_js)
        self.assertIn("setLayoutProperty", map_js)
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


class SouthernRailwaysMapTests(SimpleTestCase):
    def test_southern_railways_map_includes_location_details_and_selection(self):
        from locations import views

        request = RequestFactory().get("/southern-railways-area-map/")
        locations = [
            {
                "id": 42,
                "name": "Station",
                "wikiname": "Station",
                "wikislug": "Station",
                "disused_stations_slug": "station/index.shtml",
                "opened": "1900-01-01",
                "closed": None,
                "media_url": None,
                "notes": "Location notes",
                "postcode": "AB1 2CD",
                "atcocode": "123456",
                "tiploccode": "STATION",
                "crscode": "STA",
                "easting": 400000,
                "northing": 100000,
                "st_x": -1.0,
                "st_y": 51.0,
            }
        ]

        with (
            patch.object(views, "execute_sql", side_effect=[[], locations]) as query,
            patch.object(views.BRMPhotos.objects, "filter") as photo_filter,
            patch.object(
                views, "create_folium_map", return_value="map"
            ) as create_map,
            patch.object(views, "render", return_value="response") as render,
        ):
            photo_filter.return_value.order_by.return_value.values_list.return_value = [
                (42, "051462")
            ]
            response = views.southern_railways_area_map(request)

        self.assertEqual(response, "response")
        locations_sql = query.call_args_list[1].args[0]
        for column in (
            "'' AS \"opened\"",
            "'' AS \"closed\"",
            'a."disused_stations_slug"',
            'a."postcode"',
            'a."atcocode"',
            'a."tiploccode"',
            'a."crscode"',
            'a."easting"',
            'a."northing"',
            'a."media_url"',
            'a."notes"',
            'AS "st_x"',
            'AS "st_y"',
        ):
            self.assertIn(column, locations_sql)
        self.assertIn("SELECT ST_MakeEnvelope(", locations_sql)
        self.assertIn(") AS geometry", locations_sql)
        self.assertNotIn("JOIN ST_MakeEnvelope(", locations_sql)
        photo_filter.assert_called_once_with(location_id__in=[42])
        create_map.assert_called_once_with(
            [],
            [
                {
                    **locations[0],
                    "photo_urls": [
                        "https://www.bluebell-railway-museum.co.uk/archive/photos2/051/462.jpg"
                    ],
                    "nls_url": (
                        "https://maps.nls.uk/geo/explore/print/"
                        "#zoom=17&lat=51.0&lon=-1.0&layers=168&b=5"
                    ),
                    "nls_url_1944_1973": (
                        "https://maps.nls.uk/geo/explore/print/"
                        "#zoom=17&lat=51.0&lon=-1.0&layers=173&b=5"
                    ),
                }
            ],
            timeline=False,
            highlight_locations_on_click=True,
            location_details_on_click=True,
            initial_center=(-1.8, 51.07),
            initial_zoom=8,
        )
        self.assertEqual(
            render.call_args.args[2],
            {"map": "map", "title": "Southern Railways Area Map"},
        )


class LoginRequiredMiddlewareTests(SimpleTestCase):
    def test_southern_railways_map_is_accessible_to_anonymous_users(self):
        request = RequestFactory().get("/locations/southern_railways_area_map/")
        request.user = AnonymousUser()
        response = HttpResponse("public")
        get_response = Mock(return_value=response)

        result = LoginRequiredMiddleware(get_response)(request)

        self.assertIs(result, response)
        get_response.assert_called_once_with(request)

    def test_other_views_still_require_login(self):
        request = RequestFactory().get("/locations/locations/")
        request.user = AnonymousUser()
        get_response = Mock(return_value=HttpResponse("private"))

        response = LoginRequiredMiddleware(get_response)(request)

        self.assertEqual(response.status_code, 302)
        self.assertIn("next=/locations/locations/", response["Location"])
        get_response.assert_not_called()


class MapTemplateMenuTests(SimpleTestCase):
    def test_nopython_page_loads_static_map_assets_and_saved_json(self):
        rendered = render_to_string(
            "locations/southern_railways_area_map_nopython.html", {}
        )

        self.assertIn('href="/static/locations/maplibre_map.css"', rendered)
        self.assertIn(
            'src="/static/locations/maplibre_map.js"', rendered
        )
        self.assertIn('data-map-data-url="/media/map_data.json"', rendered)
        self.assertIn('data-map-id="southern-railways-area-map"', rendered)
        self.assertNotIn("<script>\n", rendered)

    def test_map_page_hides_menu_for_anonymous_users(self):
        rendered = render_to_string(
            "locations/folium_map.html",
            {"title": "Southern Railways Area Map", "map": None, "user": AnonymousUser()},
        )

        self.assertNotIn('<nav class="navbar', rendered)
        self.assertIn("Southern Railways Area Map", rendered)
        self.assertIn('href="/static/locations/maplibre_map.css"', rendered)

    def test_map_page_keeps_menu_for_authenticated_users(self):
        rendered = render_to_string(
            "locations/folium_map.html",
            {
                "title": "Southern Railways Area Map",
                "map": None,
                "user": SimpleNamespace(is_authenticated=True, username="test"),
            },
        )

        self.assertIn('<nav class="navbar', rendered)
