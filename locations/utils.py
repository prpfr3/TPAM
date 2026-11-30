import json
import logging
import osm2geojson
import requests

import concurrent.futures
from html import escape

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
    with connection.cursor() as cursor:
        cursor.execute(sql, parameters)

        # Get the column names from the description attribute
        columns = [col[0] for col in cursor.description]

        # Fetch all rows from the result
        rows = cursor.fetchall()
        return [dict(zip(columns, row)) for row in rows]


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
    elrs,
    locations,
    base_location=None,
    height=650,
    width=1500,
    timeline=False,
    highlight_locations_on_click=False,
    location_details_on_click=False,
    initial_center=None,
    initial_zoom=13,
):

    # def create_folium_map(
    #     elrs, locations, base_location=None, height=650, width=1100, timeline=False
    # ):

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

    def build_location_popup(loc, open_details_dialog=False):
        st_x, st_y = loc.get("st_x"), loc.get("st_y")
        display_name = str(
            loc.get("name") or loc.get("wikiname") or f"({st_y}, {st_x})"
        )

        if open_details_dialog and loc.get("id") is not None:
            popup_name = (
                '<a href="#" class="location-details-link" '
                f'data-location-id="{escape(str(loc["id"]), quote=True)}">'
                f"{escape(display_name)}</a>"
            )
        elif loc.get("wikislug"):
            try:
                url = reverse("locations:location_by_slug", args=[loc["wikislug"]])
                popup_name = (
                    f'<a href="{escape(url, quote=True)}" target="_blank">'
                    f"{escape(display_name)}</a>"
                )
            except Exception:
                popup_name = escape(display_name)
        else:
            popup_name = escape(display_name)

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
        popup_html = (
            f"<div class='location-popup-content'>"
            f"{img_html}<span>{popup_name}{opened_html}{closed_html}</span>"
            f"<div class='location-popup-notes'>{loc.get('notes', '') if loc.get('notes') else ''}</div>"
            f"</div>"
        )

        return popup_html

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
        popup_html = build_location_popup(base_location)

        base_feature = {
            "type": "Feature",
            "geometry": {
                "type": "Point",
                "coordinates": [base_coords[1], base_coords[0]],
            },
            "properties": {
                "popup_html": popup_html,
            },
        }

    location_features = []
    if locations:
        for loc in locations:
            if loc.get("st_x") is None or loc.get("st_y") is None:
                continue

            coords = (loc["st_y"], loc["st_x"])
            bounding_box = extend_bounding_box(bounding_box, coords)
            popup_html = build_location_popup(
                loc, open_details_dialog=location_details_on_click
            )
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
                        "id": loc.get("id"),
                        "popup_html": popup_html,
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
        "location_photos": {
            str(loc["id"]): loc.get("photo_urls") or []
            for loc in locations or []
            if loc.get("id") is not None
        },
        "base_location_photos": (
            (base_location.get("photo_urls") or []) if base_location else []
        ),
        "highlight_locations_on_click": highlight_locations_on_click,
        "location_details": {
            str(loc["id"]): {
                key: loc.get(key)
                for key in (
                    "name",
                    "wikiname",
                    "wikislug",
                    "disused_stations_slug",
                    "opened",
                    "closed",
                    "media_url",
                    "notes",
                    "st_x",
                    "st_y",
                    "postcode",
                    "atcocode",
                    "tiploccode",
                    "crscode",
                    "easting",
                    "northing",
                    "nls_url",
                    "nls_url_1944_1973",
                )
            }
            for loc in locations or []
            if location_details_on_click and loc.get("id") is not None
        },
        "initial_center": initial_center,
        "initial_zoom": initial_zoom,
        "base_location": {
            "type": "FeatureCollection",
            "features": [base_feature] if base_feature else [],
        },
        "bounds": bounds,
    }
    map_data_json = json.dumps(map_data, ensure_ascii=True).replace("<", "\\u003c")
    map_id = f"maplibre-{uuid4().hex}"
    width_css = f"{width}px" if isinstance(width, (int, float)) else width
    height_css = f"{height}px" if isinstance(height, (int, float)) else height

    return f"""
        <div id="{map_id}" class="maplibre-map" role="application"
            aria-label="Interactive map"
            style="position: relative; width: 100%; max-width: {width_css}; height: {height_css}; margin: 0 auto;">
        </div>
        <style>
            .maplibregl-popup.location-popup {{
                max-width: min(530px, calc(100vw - 32px)) !important;
            }}
            .maplibregl-popup.location-popup .maplibregl-popup-content {{
                box-sizing: border-box;
                width: max-content;
                max-width: min(530px, calc(100vw - 32px));
                padding: 12px;
                border: 2px solid #0e5323;
                border-radius: 8px;
                box-shadow: 0 2px 8px rgba(0, 0, 0, 0.18);
            }}
            .location-popup-content {{
                display: inline-block;
                width: max-content;
                max-width: 500px;
                overflow-wrap: anywhere;
                white-space: normal;
                font-size: 20px;
                line-height: 1.5;
            }}
            .location-popup-content img {{
                max-width: 100%;
                height: auto;
            }}
            .location-popup-notes {{
                max-width: 500px;
                max-height: 500px;
                margin-top: 8px;
                overflow-y: auto;
                text-align: justify;
                overflow-wrap: anywhere;
                white-space: normal;
            }}
            .location-photo-lightbox {{
                box-sizing: border-box;
                max-width: 96vw;
                max-height: 96vh;
                padding: 48px 12px 12px;
                border: 0;
                background: #111;
            }}
            .location-photo-lightbox::backdrop {{
                background: rgba(0, 0, 0, 0.85);
            }}
            .location-photo-lightbox img {{
                display: block;
                max-width: calc(96vw - 24px);
                max-height: calc(96vh - 60px);
                object-fit: contain;
            }}
            .location-photo-lightbox button {{
                position: absolute;
                top: 8px;
                right: 8px;
                padding: 6px 10px;
                border: 1px solid #fff;
                color: #fff;
                background: #333;
                cursor: pointer;
            }}
            .location-photo-lightbox .photo-lightbox-buy {{
                display: block;
                width: max-content;
                margin: 12px auto 0;
                padding: 8px 16px;
                border-radius: 4px;
                color: #fff;
                background: #0d6efd;
                font-weight: bold;
                text-decoration: none;
            }}
            .location-details-dialog {{
                box-sizing: border-box;
                width: min(650px, calc(100vw - 32px));
                max-width: calc(100vw - 32px);
                max-height: 85vh;
                overflow-y: auto;
                padding: 24px;
                border: 0;
                border-radius: 8px;
                color: #222;
                background: #fff;
            }}
            .location-details-dialog::backdrop {{
                background: rgba(0, 0, 0, 0.65);
            }}
            .location-details-dialog img {{
                display: block;
                max-width: 100%;
                max-height: 300px;
                margin-bottom: 16px;
                object-fit: contain;
            }}
            .location-details-dialog .location-detail-notes {{
                margin-top: 16px;
                white-space: pre-wrap;
                overflow-wrap: anywhere;
            }}
            .location-details-dialog .location-detail-links {{
                display: flex;
                flex-wrap: wrap;
                gap: 12px;
                margin-top: 16px;
            }}
            .location-details-dialog .location-details-close {{
                position: absolute;
                top: 8px;
                right: 8px;
            }}
        </style>
        <script src="https://unpkg.com/maplibre-gl@5.6.2/dist/maplibre-gl.js"></script>
        <script>
            (function () {{
                const data = {map_data_json};
                const map = new maplibregl.Map({{
                    container: "{map_id}",
                    style: "https://tiles.openfreemap.org/styles/liberty",
                    center: data.initial_center || [-0.1276, 51.5072],
                    zoom: data.initial_zoom || 13,
                    attributionControl: true
                }});
                const mapContainer = document.getElementById("{map_id}");
                const photoLightbox = document.createElement("dialog");
                photoLightbox.className = "location-photo-lightbox";
                photoLightbox.setAttribute("aria-label", "Photo viewer");
                const lightboxImage = document.createElement("img");
                const buyItLink = document.createElement("a");
                buyItLink.className = "photo-lightbox-buy";
                buyItLink.textContent = "Buy It";
                buyItLink.target = "_blank";
                buyItLink.rel = "noopener noreferrer";
                buyItLink.hidden = true;
                const lightboxCloseButton = document.createElement("button");
                lightboxCloseButton.type = "button";
                lightboxCloseButton.textContent = "Close";
                lightboxCloseButton.addEventListener("click", function () {{
                    photoLightbox.close();
                }});
                photoLightbox.addEventListener("click", function (event) {{
                    if (event.target === photoLightbox) photoLightbox.close();
                }});
                photoLightbox.appendChild(lightboxCloseButton);
                photoLightbox.appendChild(lightboxImage);
                photoLightbox.appendChild(buyItLink);
                document.body.appendChild(photoLightbox);

                const locationDetailsDialog = document.createElement("dialog");
                locationDetailsDialog.className = "location-details-dialog";
                locationDetailsDialog.setAttribute(
                    "aria-label",
                    "Location details"
                );
                const locationDetailsCloseButton =
                    document.createElement("button");
                locationDetailsCloseButton.type = "button";
                locationDetailsCloseButton.className = "location-details-close";
                locationDetailsCloseButton.textContent = "Close";
                locationDetailsCloseButton.addEventListener("click", function () {{
                    locationDetailsDialog.close();
                }});
                const locationDetailsTitle = document.createElement("h2");
                const locationDetailsContent = document.createElement("div");
                locationDetailsDialog.appendChild(locationDetailsCloseButton);
                locationDetailsDialog.appendChild(locationDetailsTitle);
                locationDetailsDialog.appendChild(locationDetailsContent);
                document.body.appendChild(locationDetailsDialog);

                function openLocationDetails(locationId) {{
                    const details = data.location_details[String(locationId)];
                    if (!details) return;

                    locationDetailsTitle.textContent =
                        details.name || details.wikiname || "Location details";
                    locationDetailsContent.replaceChildren();

                    if (details.media_url) {{
                        const image = document.createElement("img");
                        image.src = details.media_url;
                        image.alt = locationDetailsTitle.textContent;
                        locationDetailsContent.appendChild(image);
                    }}

                    const fields = [
                        ["Opened", details.opened],
                        ["Closed", details.closed],
                        ["Postcode", details.postcode],
                        ["ATCO code", details.atcocode],
                        ["TIPLOC code", details.tiploccode],
                        ["CRS code", details.crscode],
                        [
                            "Longitude / latitude",
                            details.st_x !== null && details.st_y !== null
                                ? details.st_x + ", " + details.st_y
                                : null
                        ],
                        [
                            "Eastings / northings",
                            details.easting !== null && details.northing !== null
                                ? details.easting + ", " + details.northing
                                : null
                        ]
                    ];
                    fields.forEach(function (field) {{
                        if (field[1] === null || field[1] === undefined || field[1] === "") {{
                            return;
                        }}
                        const detail = document.createElement("p");
                        const label = document.createElement("strong");
                        label.textContent = field[0] + ": ";
                        detail.appendChild(label);
                        detail.appendChild(
                            document.createTextNode(String(field[1]))
                        );
                        locationDetailsContent.appendChild(detail);
                    }});

                    if (details.notes) {{
                        const notesHeading = document.createElement("h3");
                        notesHeading.textContent = "Notes";
                        const notes = document.createElement("div");
                        notes.className = "location-detail-notes";
                        notes.textContent = details.notes;
                        locationDetailsContent.appendChild(notesHeading);
                        locationDetailsContent.appendChild(notes);
                    }}

                    const links = [];
                    if (details.wikislug) {{
                        links.push([
                            "Wikipedia",
                            "https://en.wikipedia.org/wiki/" +
                                encodeURIComponent(details.wikislug)
                        ]);
                    }}
                    if (details.disused_stations_slug) {{
                        links.push([
                            "Disused Stations Website",
                            "http://disused-stations.org.uk/" +
                                details.disused_stations_slug
                        ]);
                    }}
                    if (details.nls_url) {{
                        links.push(["NLS Map 1900 Series", details.nls_url]);
                    }}
                    if (details.nls_url_1944_1973) {{
                        links.push([
                            "NLS Map 1944-1973 Series",
                            details.nls_url_1944_1973
                        ]);
                    }}
                    if (links.length) {{
                        const linkList = document.createElement("div");
                        linkList.className = "location-detail-links";
                        links.forEach(function (linkInfo) {{
                            const link = document.createElement("a");
                            link.href = linkInfo[1];
                            link.target = "_blank";
                            link.rel = "noopener noreferrer";
                            link.textContent = linkInfo[0];
                            linkList.appendChild(link);
                        }});
                        locationDetailsContent.appendChild(linkList);
                    }}

                    locationDetailsDialog.showModal();
                }}

                mapContainer.addEventListener("click", function (event) {{
                    const link = event.target.closest
                        ? event.target.closest(".location-details-link")
                        : null;
                    if (!link || !mapContainer.contains(link)) return;
                    event.preventDefault();
                    openLocationDetails(link.getAttribute("data-location-id"));
                }});

                function openPhotoLightbox(photoUrl, index) {{
                    lightboxImage.src = photoUrl;
                    lightboxImage.alt = "Archive photo " + (index + 1);
                    const photoIdMatch = photoUrl.match(
                        /\/(\d+)\/(\d+)\.jpg(?:[?#].*)?$/i
                    );
                    if (
                        photoIdMatch &&
                        photoIdMatch[1].length === 3 &&
                        photoIdMatch[2].length === 3
                    ) {{
                        buyItLink.href =
                            "https://southern-railways-archive.com/product/" +
                            photoIdMatch[1] + photoIdMatch[2] + "/";
                        buyItLink.hidden = false;
                    }} else {{
                        buyItLink.removeAttribute("href");
                        buyItLink.hidden = true;
                    }}
                    photoLightbox.showModal();
                }}

                let photoStrip = null;
                function renderPhotoGallery(photoUrls, ariaLabel) {{
                    if (photoStrip) photoStrip.remove();
                    photoStrip = null;
                    if (!Array.isArray(photoUrls) || !photoUrls.length) return;

                    photoStrip = document.createElement("div");
                    photoStrip.setAttribute("aria-label", ariaLabel);
                    photoStrip.style.cssText =
                        "position: absolute; bottom: 0; left: 0; right: 0; " +
                        "z-index: 2; height: 160px; overflow-x: auto; " +
                        "overflow-y: hidden;";
                    const photoBar = document.createElement("div");
                    photoBar.style.cssText =
                        "clear: both; display: block; height: 160px; " +
                        "width: " + (photoUrls.length * 220) + "px; " +
                        "padding-right: 0; font-family: 'Roboto Condensed', sans-serif; " +
                        "font-weight: 300; unicode-bidi: isolate; " +
                        "background-color: rgba(0, 0, 0, 0.6);";
                    photoUrls.forEach(function (photoUrl, index) {{
                        const tile = document.createElement("button");
                        tile.type = "button";
                        tile.setAttribute(
                            "aria-label",
                            "View photo " + (index + 1)
                        );
                        tile.addEventListener("click", function () {{
                            openPhotoLightbox(photoUrl, index);
                        }});
                        tile.style.cssText =
                            "position: relative; display: block; float: left; " +
                            "width: 216px; height: 144px; margin: 4px 4px 0 0; " +
                            "padding: 0; border: 0; cursor: pointer; " +
                            "background-image: url(" + JSON.stringify(photoUrl) + "); " +
                            "background-position: 50% 50%; background-repeat: no-repeat; " +
                            "background-size: 120% auto; " +
                            "border-radius: 20px 20px 0 0; overflow: hidden; " +
                            "box-shadow: inset 0 0 58px -8px rgb(0, 0, 0); " +
                            "transition: all 0.3s ease; opacity: 1;";
                        photoBar.appendChild(tile);
                    }});
                    photoStrip.appendChild(photoBar);
                    mapContainer.appendChild(photoStrip);
                }}
                renderPhotoGallery(
                    data.base_location_photos,
                    "Base location photos"
                );
                if (data.bounds && !data.initial_center) {{
                    map.fitBounds(data.bounds, {{
                        padding: 40,
                        maxZoom: 14,
                        animate: false
                    }});
                }}
                map.addControl(new maplibregl.NavigationControl());
                map.addControl(new maplibregl.ScaleControl());
                map.on("error", function (event) {{
                    console.error("MapLibre map error:", event.error);
                }});

                map.on("load", function () {{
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
                        // map.on("mouseenter", "routes-line", function () {{
                        //     map.getCanvas().style.cursor = "pointer";
                        //     map.setPaintProperty("routes-line", "line-color", "yellow");
                        //     map.setPaintProperty("routes-line", "line-width", 6);
                        // }});
                        // map.on("mouseleave", "routes-line", function () {{
                        //     map.getCanvas().style.cursor = "";
                        //     map.setPaintProperty("routes-line", "line-color", "#c94f1a");
                        //     map.setPaintProperty("routes-line", "line-width", 3);
                        // }});
                    }}

                    if (data.locations.features.length) {{
                        const locationsSource = {{
                            type: "geojson",
                            data: data.locations
                        }};
                        if (data.highlight_locations_on_click) {{
                            locationsSource.promoteId = "id";
                        }}
                        map.addSource("locations", locationsSource);
                        map.addLayer({{
                            id: "locations-points",
                            type: "circle",
                            source: "locations",
                            paint: {{
                                "circle-color": [
                                    "case",
                                    ["boolean", ["feature-state", "selected"], false],
                                    "#D55E00",
                                    "#0072B2"
                                ],
                                "circle-radius": data.highlight_locations_on_click
                                    ? [
                                        "case",
                                        ["boolean", ["feature-state", "selected"], false],
                                        10,
                                        7
                                    ]
                                    : 7,
                                "circle-stroke-color": "#fff",
                                "circle-stroke-width": data.highlight_locations_on_click
                                    ? [
                                        "case",
                                        ["boolean", ["feature-state", "selected"], false],
                                        3,
                                        1
                                    ]
                                    : 1,
                                "circle-opacity": 0.8
                            }}
                        }});

                        let selectedLocationId = null;
                        map.on("click", "locations-points", function (event) {{
                            const features = map.queryRenderedFeatures(event.point, {{
                                layers: ["locations-points"]
                            }});
                            if (!features.length) return;
                            const selectedFeature = features[0];
                            if (data.highlight_locations_on_click) {{
                                if (selectedLocationId !== null) {{
                                    map.setFeatureState(
                                        {{ source: "locations", id: selectedLocationId }},
                                        {{ selected: false }}
                                    );
                                }}
                                selectedLocationId = selectedFeature.id;
                                map.setFeatureState(
                                    {{ source: "locations", id: selectedLocationId }},
                                    {{ selected: true }}
                                );
                                map.easeTo({{
                                    center: selectedFeature.geometry.coordinates
                                }});
                            }}
                            const popupHtml = features
                                .map(function (feature) {{
                                    return feature.properties.popup_html;
                                }})
                                .filter(Boolean)
                                .join("<hr>");
                            new maplibregl.Popup({{
                                className: "location-popup",
                                maxWidth: "530px"
                            }})
                                .setLngLat(features[0].geometry.coordinates)
                                .setHTML(popupHtml)
                                .addTo(map);
                            if (data.highlight_locations_on_click) {{
                                renderPhotoGallery(
                                    data.location_photos[String(selectedFeature.id)] || [],
                                    "Location photos"
                                );
                            }}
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
                                "circle-color": "#D55E00",
                                "circle-stroke-color": "#fff",
                                "circle-stroke-width": 2
                            }}
                        }});
                        map.on("click", "base-location-point", function (event) {{
                            const feature = event.features[0];
                            new maplibregl.Popup({{
                                className: "location-popup",
                                maxWidth: "530px"
                            }})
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
                    layerControlButton.style.cssText =
                        "width: auto; padding: 0 10px; font-weight: bold; " +
                        "color: #fff; background-color: #0d6efd;";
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

                    let hasSelectableLayers = false;

                    function addLayerToggle(labelText, layerId) {{
                        if (!map.getLayer(layerId)) return;
                        const label = document.createElement("label");
                        label.style.cssText =
                                "display: flex; align-items: center; gap: 3px; margin-top: 3px; cursor: pointer;";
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

                    addLayerToggle("Routes", "routes-line");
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
