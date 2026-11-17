import json
import logging
import osm2geojson
import requests

import concurrent.futures

from django.http import HttpResponseRedirect
from django.shortcuts import render
from django.urls import reverse, resolve
from django.views import View
from django.db import connection
from django.conf import settings
from datetime import datetime
from typing import Any, Dict, List, Optional
from uuid import uuid4
from storymaps.views import get_wikipedia_summary
from shapely.geometry import shape, mapping

from .forms import *

logger = logging.getLogger(__name__)

# locations/converters.py


class WikipediaSlugConverter:
    # Accept:
    # - ASCII letters, digits
    # - underscores, hyphens
    # - ampersands, parentheses, commas, periods
    # - percent-encoded sequences (%XX)
    # - unicode characters (via .+)
    regex = r"[A-Za-z0-9_\-\&\(\)\.,%]+"

    def to_python(self, value):
        return value

    def to_url(self, value):
        return value


def is_valid_yyyy_mm_dd(s):
    try:
        datetime.strptime(s, "%Y-%m-%d")
        return True
    except Exception:
        return False


class RegionSelectView(View):
    template_name = "locations/region_select.html"
    redirect_view_name = None

    def get_redirect_view_name(self):
        if self.redirect_view_name is None:
            raise NotImplementedError("Subclasses must provide a redirect_view_name.")
        return self.redirect_view_name

    def get(self, request):
        region_form = RegionChoiceForm()
        context = {"region_form": region_form}
        return render(request, self.template_name, context)

    def post(self, request):
        region_form = RegionChoiceForm(request.POST)
        if region_form.is_valid():
            geo_area = region_form.cleaned_data["regions"]
            redirect_view_name = self.get_redirect_view_name()
            redirect_url = reverse(redirect_view_name, args=[geo_area])

            # This class can be called by a function or a class, either of which
            # provides a redirect view. If called by a CBV then kwargs needs to be returned
            # Check if the redirect_view is a class-based view
            if callable(redirect_view_name):
                view_name = redirect_view_name.__name__
                view_args = ()
                view_kwargs = {}
                url = reverse(view_name, args=view_args, kwargs=view_kwargs)
                redirect_view_name = resolve(url).url_name

            return HttpResponseRedirect(redirect_url)
        else:
            context = {"region_form": region_form}
            return render(request, self.template_name, context)


def osm_elr_fetch(elr, bbox):

    overpass_url = "http://overpass-api.de/api/interpreter"

    # Use this query to get nearby features as well as the ELR Geojson itself

    overpass_query = f"""
        [out:json];
        area["ISO3166-1"="GB"][admin_level=2]->.a;
        way(area.a)[ref="{elr}"]->.w;
        node(around.w:50)["railway"];
        (._; .w;);
        out geom;
        """

    # If a bounding box has been pre-specified restrict the overpass ELR query to that bounding box. Otherwise get the whole of the ELR but restricting it to Great Britain so as not to pick up none British ELRs
    if bbox:
        overpass_query = f"""
            [out:json];
            (way["ref"="{elr}"]["railway"]{bbox};
            );
            out geom;
            """

    else:
        overpass_query = f"""
            [out:json];    
            area["ISO3166-1"="GB"][admin_level=2]->.a;
            way(area.a)["ref"="{elr}"]["railway"];
            out geom;
            """

    response = requests.get(overpass_url, params={"data": overpass_query})
    data = response.json()

    # Convert OSM json to Geojson. Warning ! The osm2geojson utility is still under development
    return osm2geojson.json2geojson(data)


def _fetch_wiki_summary(slug: str) -> str:
    """Helper function to fetch Wikipedia summaries safely."""
    url = f"https://en.wikipedia.org/wiki/{slug}"
    try:
        return get_wikipedia_summary(url)
    except Exception as e:
        logger.error("Failed to fetch Wikipedia summary for %s: %s", url, e)
        return ""


def generate_storymap(
    request, headline: str, text: str, locations: Optional[List[Dict[str, Any]]] = None
) -> str:
    """
    Generates a JSON storymap dictionary from headline, text, and location data.
    Uses ThreadPoolExecutor to fetch missing Wikipedia summaries in parallel.
    """
    if not locations:
        locations = []

    # 1. Pre-fetch Wikipedia summaries in parallel for locations missing notes
    wiki_cache = {}

    # Use a set to deduplicate requests if multiple locations share the same wikislug
    slugs_to_fetch = {
        loc["wikislug"]
        for loc in locations
        if not loc.get("notes") and loc.get("wikislug")
    }

    if slugs_to_fetch:
        # max_workers=5 prevents hammering the Wikipedia API and getting rate-limited
        with concurrent.futures.ThreadPoolExecutor(max_workers=5) as executor:
            # Map futures to their respective slugs
            future_to_slug = {
                executor.submit(_fetch_wiki_summary, slug): slug
                for slug in slugs_to_fetch
            }

            # Collect results as they complete
            for future in concurrent.futures.as_completed(future_to_slug):
                slug = future_to_slug[future]
                wiki_cache[slug] = future.result()

    # 2. Initialize the slides list with the header slide
    slides = [
        {
            "location_line": "true",
            "type": "overview",
            "media": {"caption": "", "credit": "", "url": ""},
            "text": {"headline": headline, "text": text},
        }
    ]

    # 3. Build the location slides declaratively
    for loc in locations:
        notes = loc.get("notes")
        wikislug = loc.get("wikislug")
        media_url = None
        raw_url = loc.get("media_url")

        if raw_url:
            if raw_url.startswith("http://") or raw_url.startswith("https://"):
                media_url = raw_url
            else:
                # 1. Create the local path (e.g., "/media/uploads/image.jpg")
                local_path = f"{settings.MEDIA_URL}{raw_url.lstrip('/')}"

                # print(f'{local_path=}')
                # 2. Convert it to a fully qualified URL (e.g., "https://yoursite.com/media/uploads/image.jpg")
                media_url = request.build_absolute_uri(local_path)

        # print(raw_url, media_url)

        # Resolve the text: Use notes if available, otherwise check our prefetched cache
        slide_text = notes
        if not slide_text and wikislug:
            slide_text = wiki_cache.get(wikislug, "")

        slides.append(
            {
                "background": {"url": ""},
                "location": {
                    "lat": loc.get("st_y"),
                    "lon": loc.get("st_x"),
                    "notes": notes,
                    "zoom": "12",
                },
                "media": {
                    "caption": loc.get("media_caption"),
                    "credit": loc.get("media_credit"),
                    "url": media_url,
                },
                "text": {
                    "headline": loc.get("name") or None,
                    "text": slide_text or "",
                },
            }
        )

    tile_url = request.build_absolute_uri(
        reverse("storymaps:proxy_tile", args=(0, 0, 0))
    ).replace("/0/0/0/", "/{z}/{x}/{y}/")

    # 4. Construct the final dictionary
    storymap_dict = {
        "storymap": {
            "attribution": "Wikipedia / OpenStreetMaps",
            "call_to_action": True,
            "call_to_action_text": "Up and Down the Line",
            "map_as_image": False,
            "map_subdomains": "",
            "map_type": tile_url,
            "slides": slides,
            "zoomify": False,
        }
    }

    # 5. Safely serialize to JSON
    try:
        return json.dumps(storymap_dict)
    except (TypeError, ValueError) as e:
        logger.error("Failed to serialize storymap to JSON: %s", e)
        # Return a safe fallback rather than crashing the calling view
        return json.dumps({"storymap": {"slides": []}})


def execute_sql_nofieldnames(sql, parameters):

    try:
        with connection.cursor() as cursor:
            cursor.execute(sql, parameters)
            result = cursor.fetchall()

    except Exception as e:
        print(e)

    return result


def execute_sql(sql, parameters):

    try:
        with connection.cursor() as cursor:
            cursor.execute(sql, parameters)

            # Get the column names from the description attribute
            columns = [col[0] for col in cursor.description]

            # Fetch all rows from the result
            rows = cursor.fetchall()
            # Create a list of dictionaries where each dictionary represents a row
            result = [dict(zip(columns, row)) for row in rows]

    except Exception as e:
        print(e)

    return result


# Function to format tags as an HTML list
def format_tags_as_list(tags_dict):
    formatted_tags = "<ul>"
    for key, value in tags_dict.items():
        formatted_tags += f"<li>{key}: {value}</li>"
    formatted_tags += "</ul>"
    return formatted_tags


def fetch_route_locations(route):
    """ """
    routemaps = route.wikipedia_routemaps.all()

    if not routemaps:
        return None  # No routemaps found, return None

    sql = """
    SELECT DISTINCT ON (a."id") 
        a."id", a."wikiname", a."wikislug", a."name",
        ST_Y(ST_CENTROID(a.geometry)),
        ST_X(ST_CENTROID(a.geometry)),
        a."notes",
        a."media_url"
    FROM "locations_location" AS a
    INNER JOIN "locations_routelocation" AS b
        ON (a."id" = b."location_fk_id")
    WHERE a."geometry" IS NOT NULL AND b."routemap_id" = %s
    ORDER BY a."id";  -- Ensure consistent ordering for DISTINCT ON"""

    results = []
    for routemap in routemaps:
        results.extend(
            execute_sql(sql, [routemap.id])
        )  # Execute SQL for each routemap and collect results

    return results or None  # Return all collected results or None if no results


def create_folium_map(
    elrs, locations, base_location=None, height=650, width=1100, timeline=False
):

    bounding_box = None

    def format_date(date_str, fmt="%d-%m-%Y"):
        if not date_str:
            return ""
        try:
            return datetime.strptime(date_str, "%Y-%m-%d").strftime(fmt)
        except Exception:
            return ""

    def extend_bounding_box(bbox, coords):
        if bbox is None:
            return [coords, coords]
        (min_lat, min_lon), (max_lat, max_lon) = bbox
        lat, lon = coords
        return [
            (min(min_lat, lat), min(min_lon, lon)),
            (max(max_lat, lat), max(max_lon, lon)),
        ]

    def build_location_popup(loc):
        st_x, st_y = loc.get("st_x"), loc.get("st_y")
        display_name = loc.get("name") or loc.get("wikiname") or f"({st_y}, {st_x})"

        if loc.get("wikislug"):
            try:
                url = reverse("locations:location_by_slug", args=[loc["wikislug"]])
                popup_name = f'<a href="{url}" target="_blank">{display_name}</a>'
            except Exception:
                popup_name = display_name
        else:
            popup_name = display_name

        img_html = (
            f'<img src="{loc["media_url"]}" width="230" height="172"><br/>'
            if loc.get("media_url")
            else ""
        )

        opened_html = (
            f"<br>Opened {format_date(loc.get('opened'))}" if loc.get("opened") else ""
        )
        closed_html = (
            f"<br>Closed {format_date(loc.get('closed'))}" if loc.get("closed") else ""
        )
        popup_html = f"<div style='font-size:20px'>{img_html}<span>{popup_name}{opened_html}{closed_html}</span><div style='width: 500px; max-height: 500px; overflow-y: auto; text-align: justify; line-height: 1.5; padding: 8px; word-wrap: break-word; white-space: normal;'>{loc.get('notes', '')}</div></div>"

        tooltip_html = (
            f"<div style='width: 250px; max-height: 1000px; word-wrap: break-word; white-space: normal; font-size: 24px;'>"
            f"<strong>{popup_name}</strong>"
            f"<div style='margin-top: 4px;'>{loc.get('notes', '')}</div>"
            f"</div>"
        )

        return popup_html, tooltip_html

    def simplify_geojson_data(geojson_dict, tolerance=0.0005):
        """
        Tolerance of 0.0005 is ~55 meters.
        For rail lines, this usually cuts point count by 70-90%.
        """
        if "features" not in geojson_dict:
            return geojson_dict

        simplified_geojson = dict(geojson_dict)
        simplified_features = []
        for feature in geojson_dict["features"]:
            # Convert to Shapely object
            # geom = shape(feature["geometry"])
            # Simplify: preserve_topology=True keeps lines from self-intersecting
            # simplified_geom = geom.simplify(tolerance, preserve_topology=True)
            # Convert back to GeoJSON dict
            # feature["geometry"] = mapping(simplified_geom)

            # OPTIMIZATION: Reduce the number of properties to just name and ref
            props = feature.get("properties", {})
            simplified_feature = dict(feature)
            simplified_feature["properties"] = {
                "name": props.get("name") or props.get("ref") or "Unknown",
                "ref": props.get("ref", ""),
            }
            simplified_features.append(simplified_feature)
        simplified_geojson["features"] = simplified_features
        return simplified_geojson

    def truncate_coords(obj, precision=5):
        """
        Recursively round all coordinates in a GeoJSON-like dictionary.
        """
        if isinstance(obj, float):
            return round(obj, precision)
        elif isinstance(obj, dict):
            return {k: truncate_coords(v, precision) for k, v in obj.items()}
        elif isinstance(obj, (list, tuple)):
            return [truncate_coords(x, precision) for x in obj]
        return obj

    all_features = []
    if elrs:
        for elr in elrs:
            geojson_data = None
            if isinstance(elr, dict):
                if elr.get("features"):
                    geojson_data = elr
                elif isinstance(elr.get("geojson"), dict):
                    geojson_data = elr["geojson"]

            if not geojson_data:
                continue

            try:
                simplified = simplify_geojson_data(
                    geojson_data, tolerance=0.00001
                )  # tolerance not used in current implementation but kept for future use
                final_data = truncate_coords(simplified, precision=6)
                all_features.extend(final_data.get("features", []))
            except Exception as e:
                logger.error("Error processing ELR payload: %s", e, exc_info=True)

    base_feature = None
    if (
        base_location
        and base_location.get("st_x") is not None
        and base_location.get("st_y") is not None
    ):
        base_coords = (base_location["st_y"], base_location["st_x"])
        bounding_box = extend_bounding_box(bounding_box, base_coords)
        popup_html, tooltip_html = build_location_popup(base_location)

        base_feature = {
            "type": "Feature",
            "geometry": {
                "type": "Point",
                "coordinates": [base_coords[1], base_coords[0]],
            },
            "properties": {
                "popup_html": popup_html,
                "tooltip_html": tooltip_html,
            },
        }

    location_features = []
    if locations:
        for loc in locations:
            if loc.get("st_x") is None or loc.get("st_y") is None:
                continue

            coords = (loc["st_y"], loc["st_x"])
            bounding_box = extend_bounding_box(bounding_box, coords)
            popup_html, tooltip_html = build_location_popup(loc)
            location_features.append(
                {
                    "type": "Feature",
                    "geometry": {
                        "type": "Point",
                        "coordinates": [
                            truncate_coords(loc["st_x"]),
                            truncate_coords(loc["st_y"]),
                        ],
                    },
                    "properties": {
                        "popup_html": popup_html,
                        "tooltip_html": tooltip_html,
                    },
                }
            )

    bounds = None
    if bounding_box:
        (min_lat, min_lon), (max_lat, max_lon) = bounding_box
        bounds = [[min_lon, min_lat], [max_lon, max_lat]]

    map_data = {
        "routes": {"type": "FeatureCollection", "features": all_features},
        "locations": {"type": "FeatureCollection", "features": location_features},
        "base_location": {
            "type": "FeatureCollection",
            "features": [base_feature] if base_feature else [],
        },
        "bounds": bounds,
    }
    map_data_json = json.dumps(map_data, ensure_ascii=True).replace(
        "<", "\\u003c"
    )
    map_id = f"maplibre-{uuid4().hex}"
    width_css = f"{width}px" if isinstance(width, (int, float)) else width
    height_css = f"{height}px" if isinstance(height, (int, float)) else height

    return f"""
        <div id="{map_id}" class="maplibre-map" role="application"
            aria-label="Interactive map"
            style="width: 100%; max-width: {width_css}; height: {height_css}; margin: 0 auto;">
        </div>
        <script src="https://unpkg.com/maplibre-gl@5.6.2/dist/maplibre-gl.js"></script>
        <script>
            (function () {{
                const data = {map_data_json};
                const map = new maplibregl.Map({{
                    container: "{map_id}",
                    style: "https://tiles.openfreemap.org/styles/liberty",
                    center: [-0.1276, 51.5072],
                    zoom: 13
                }});
                if (data.bounds) {{
                    map.fitBounds(data.bounds, {{
                        padding: 40,
                        maxZoom: 14,
                        animate: false
                    }});
                }}
                map.addControl(new maplibregl.NavigationControl());
                map.addControl(new maplibregl.ScaleControl());
                map.addControl(new maplibregl.AttributionControl({{
                    customAttribution: '© <a href="https://openfreemap.org/">OpenFreeMap</a> ' +
                        '© <a href="https://www.openmaptiles.org/">OpenMapTiles</a> ' +
                        'Data from <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
                }}));
                map.on("error", function (event) {{
                    console.error("MapLibre map error:", event.error);
                }});

                map.on("load", function () {{
                    let hoverPopup = null;
                    function showTooltip(feature) {{
                        map.getCanvas().style.cursor = "pointer";
                        if (hoverPopup) hoverPopup.remove();
                        hoverPopup = new maplibregl.Popup({{
                            closeButton: false,
                            closeOnClick: false,
                            maxWidth: "280px"
                        }})
                            .setLngLat(feature.geometry.coordinates)
                            .setHTML(feature.properties.tooltip_html)
                            .addTo(map);
                    }}
                    function clearTooltip() {{
                        map.getCanvas().style.cursor = "";
                        if (hoverPopup) {{
                            hoverPopup.remove();
                            hoverPopup = null;
                        }}
                    }}

                    if (data.routes.features.length) {{
                        map.addSource("routes", {{ type: "geojson", data: data.routes }});
                        map.addLayer({{
                            id: "routes-line",
                            type: "line",
                            source: "routes",
                            paint: {{
                                "line-color": "#c94f1a",
                                "line-width": 3,
                                "line-opacity": 0.7
                            }}
                        }});
                        map.on("mouseenter", "routes-line", function () {{
                            map.getCanvas().style.cursor = "pointer";
                            map.setPaintProperty("routes-line", "line-color", "yellow");
                            map.setPaintProperty("routes-line", "line-width", 6);
                        }});
                        map.on("mouseleave", "routes-line", function () {{
                            map.getCanvas().style.cursor = "";
                            map.setPaintProperty("routes-line", "line-color", "#c94f1a");
                            map.setPaintProperty("routes-line", "line-width", 3);
                        }});
                    }}

                    if (data.locations.features.length) {{
                        map.addSource("locations", {{
                            type: "geojson",
                            data: data.locations
                        }});
                        map.addLayer({{
                            id: "locations-points",
                            type: "circle",
                            source: "locations",
                            paint: {{
                                "circle-color": "#78491c",
                                "circle-radius": 7,
                                "circle-stroke-color": "#fff",
                                "circle-stroke-width": 1,
                                "circle-opacity": 0.8
                            }}
                        }});

                        map.on("click", "locations-points", function (event) {{
                            const features = map.queryRenderedFeatures(event.point, {{
                                layers: ["locations-points"]
                            }});
                            if (!features.length) return;
                            const popupHtml = features
                                .map(function (feature) {{
                                    return feature.properties.popup_html;
                                }})
                                .filter(Boolean)
                                .join("<hr>");
                            new maplibregl.Popup({{ maxWidth: "530px" }})
                                .setLngLat(features[0].geometry.coordinates)
                                .setHTML(popupHtml)
                                .addTo(map);
                        }});
                        map.on("mouseenter", "locations-points", function (event) {{
                            showTooltip(event.features[0]);
                        }});
                        map.on("mouseleave", "locations-points", function () {{
                            clearTooltip();
                        }});
                    }}

                    if (data.base_location.features.length) {{
                        map.addSource("base-location", {{
                            type: "geojson",
                            data: data.base_location
                        }});
                        map.addLayer({{
                            id: "base-location-point",
                            type: "circle",
                            source: "base-location",
                            paint: {{
                                "circle-radius": 8,
                                "circle-color": "#d62728",
                                "circle-stroke-color": "#fff",
                                "circle-stroke-width": 2
                            }}
                        }});
                        map.on("mouseenter", "base-location-point", function (event) {{
                            showTooltip(event.features[0]);
                        }});
                        map.on("mouseleave", "base-location-point", function () {{
                            clearTooltip();
                        }});
                        map.on("click", "base-location-point", function (event) {{
                            const feature = event.features[0];
                            new maplibregl.Popup({{ maxWidth: "530px" }})
                                .setLngLat(feature.geometry.coordinates)
                                .setHTML(feature.properties.popup_html)
                                .addTo(map);
                        }});
                    }}

                    const layerControlElement = document.createElement("div");
                    layerControlElement.className =
                        "maplibregl-ctrl maplibregl-ctrl-group";
                    const layerControlButton = document.createElement("button");
                    layerControlButton.type = "button";
                    layerControlButton.textContent = "Layers";
                    layerControlButton.title = "Choose map layers";
                    layerControlButton.setAttribute("aria-label", "Choose map layers");
                    layerControlButton.setAttribute("aria-expanded", "false");
                    layerControlButton.style.cssText = "width: auto; padding: 0 10px;";
                    const layerMenu = document.createElement("div");
                    layerMenu.style.cssText =
                        "display: none; padding: 8px 10px; min-width: 150px; font-size: 13px;";
                    layerControlButton.addEventListener("click", function () {{
                        const isOpen = layerMenu.style.display === "none";
                        layerMenu.style.display = isOpen ? "block" : "none";
                        layerControlButton.setAttribute("aria-expanded", String(isOpen));
                    }});
                    layerControlElement.appendChild(layerControlButton);
                    layerControlElement.appendChild(layerMenu);

                    const layerControlTitle = document.createElement("strong");
                    layerControlTitle.textContent = "Map layers";
                    layerMenu.appendChild(layerControlTitle);
                    let hasSelectableLayers = false;

                    function addLayerToggle(labelText, layerId) {{
                        if (!map.getLayer(layerId)) return;
                        const label = document.createElement("label");
                        label.style.cssText =
                                "display: flex; align-items: center; gap: 6px; margin-top: 6px; cursor: pointer;";
                        const checkbox = document.createElement("input");
                        checkbox.type = "checkbox";
                        checkbox.checked = true;
                        checkbox.addEventListener("change", function () {{
                                map.setLayoutProperty(
                                    layerId,
                                    "visibility",
                                    checkbox.checked ? "visible" : "none"
                                );
                        }});
                        label.appendChild(checkbox);
                        label.appendChild(document.createTextNode(labelText));
                        layerMenu.appendChild(label);
                        hasSelectableLayers = true;
                    }}

                    addLayerToggle("Railway Network", "routes-line");
                    addLayerToggle(
                        "Locations (" + data.locations.features.length + ")",
                        "locations-points"
                    );
                    addLayerToggle("Base location", "base-location-point");
                    if (hasSelectableLayers) {{
                        map.addControl({{
                                onAdd: function () {{
                                    return layerControlElement;
                                }},
                                onRemove: function () {{
                                    layerControlElement.remove();
                                }}
                        }}, "top-right");
                    }}
                }});
            }})();
        </script>
    """
