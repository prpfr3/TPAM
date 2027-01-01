import json
import urllib
import folium

from django.contrib.auth.decorators import login_required
from django.core.paginator import EmptyPage, PageNotAnInteger, Paginator
from django.shortcuts import render, redirect, get_object_or_404
from django.views.generic import ListView, TemplateView
from django.db.models import Q
from django.http import HttpResponse
from django.contrib.gis.db.models.functions import Centroid, AsGeoJSON
from django.contrib.gis.measure import D
from django.conf import settings
from brmsra.models import BRMPhotos

from notes.models import Reference
from mainmenu.views import pagination

from .forms import *
from .models import *
from .utils import *

from django.contrib.contenttypes.models import ContentType

# This speeds up the route events retrieval significantly
route_content_type = ContentType.objects.get_for_model(Route)
location_content_type = ContentType.objects.get_for_model(Location)

BRMSRA_PHOTO_BASE_URL = (
    "https://www.bluebell-railway-museum.co.uk/archive/photos2"
)


def _brmsra_photo_url(reference_number):
    reference_number = str(reference_number).zfill(6)
    return (
        f"{BRMSRA_PHOTO_BASE_URL}/"
        f"{reference_number[:3]}/{reference_number[3:]}.jpg"
    )


def _nls_map_urls(latitude, longitude):
    if latitude is None or longitude is None:
        return None, None

    base_url = "https://maps.nls.uk/geo/explore/print/"
    return (
        f"{base_url}#zoom=17&lat={latitude}&lon={longitude}&layers=168&b=5",
        f"{base_url}#zoom=17&lat={latitude}&lon={longitude}&layers=173&b=5",
    )


# CODE FOR ORM IN FOLIUM MAPS
# import requests
# from django.http import HttpResponse
# from django.views.decorators.csrf import csrf_exempt
# from django.core.cache import cache

# @csrf_exempt
# def orm_tile(request, z, x, y):
#     cache_key = f"orm_tile_{z}_{x}_{y}"
#     cached = cache.get(cache_key)
#     if cached:
#         return HttpResponse(cached, content_type="image/png")

#     url = f"https://a.tiles.openrailwaymap.org/standard/{z}/{x}/{y}.png"
#     r = requests.get(url, headers={"User-Agent": "Mozilla/5.0"})

#     if r.status_code == 200:
#         cache.set(cache_key, r.content, timeout=60 * 60 * 24)  # cache for 24 hours
#         return HttpResponse(r.content, content_type="image/png")

#     return HttpResponse(status=r.status_code)

def index(request):
    return render(request, "locations/index.html")


def routes_southern(request):
    return render(request, "locations/routes_southern.html")


def locations(request):
    errors = None
    items_per_page = 60

    # Load selection criteria from session if available, fallback to form data otherwise
    if request.method == "POST":
        selection_criteria = LocationSelectionForm(request.POST)
        if selection_criteria.is_valid():
            # Save criteria to session
            request.session["selection_criteria"] = request.POST.dict()
            return redirect(request.path_info)
    else:
        # Initialize form with session-stored data or empty
        form_data = request.session.get("selection_criteria", None)
        selection_criteria = LocationSelectionForm(form_data)

    # Default to all records if no valid selection criteria
    queryset = Location.objects.order_by("name")

    if not selection_criteria.is_valid():
        errors = selection_criteria.errors
    else:
        query = Q()
        name_query = selection_criteria.cleaned_data.get("name", "")
        categories_query = selection_criteria.cleaned_data.get("categories", "")

        if name_query:
            query &= Q(name__icontains=name_query)

        if categories_query:
            query &= Q(categories__category__icontains=categories_query.category)

        queryset = Location.objects.filter(query).distinct().order_by("name")

    queryset = pagination(request, queryset, items_per_page)

    context = {
        "selection_criteria": selection_criteria,
        "errors": errors,
        "queryset": queryset,
        "object_type": "Locations",
        "url_name": "locations:location_by_slug",
        "url_arg": "slug",
    }
    return render(request, "locations/lists.html", context)


def routes_timeline(request):

    route_events = (
        LocationHistoricEvent.objects.filter(content_type=route_content_type)
        .select_related("event_type")
        .prefetch_related("content_object")
        .order_by("datefield")
    )

    events_json = "[]"
    if route_events.exists():
        events_json = events_timeline(route_events)

    return render(
        request, "locations/routes_timeline.html", {"timeline_json": events_json}
    )


def location(request, location_id):
    location = get_object_or_404(Location, id=location_id)
    return redirect("locations:location_by_slug", slug=location.slug, permanent=True)


def location_by_slug(request, slug):
    location = (
        Location.objects.annotate(centroid=Centroid("geometry"))
        .annotate(centroid_json=AsGeoJSON("centroid"))
        .get(slug=slug)
    )
    categories = location.categories.all()
    posts = location.posts.all()
    references = location.references.all()
    location_events = (
        LocationHistoricEvent.objects.filter(
            object_id=location.id, content_type=location_content_type
        )
        .select_related("event_type")
        .order_by("datefield")
    )

    events_json = events_timeline(location_events) if location_events else None

    x = y = None
    has_coords = False

    try:
        if location.centroid_json:
            centroid = json.loads(location.centroid_json)
            coords = centroid.get("coordinates")

            if (
                isinstance(coords, (list, tuple))
                and len(coords) == 2
                and all(v is not None for v in coords)
            ):
                x, y = coords
                has_coords = True
    except (json.JSONDecodeError, TypeError, ValueError):
        pass

    if has_coords:
        location_map_html = build_location_map(id=location.id)
        nls_url, nls_url_1944_1973 = _nls_map_urls(y, x)
    else:
        nls_url = None
        nls_url_1944_1973 = None
        location_map_html = None

    context = {
        "posts": posts,
        "location": location,
        "location_events": location_events,
        "timeline_json": events_json,
        "categories": categories,
        "map": location_map_html,
        "title": location.name,
        "nls_url": nls_url,
        "nls_url_1944_1973": nls_url_1944_1973,
        "references": references,
    }

    return render(request, "locations/location.html", context)


def build_location_map(id):
    location = get_object_or_404(Location, id=id)

    ref_point = location.geometry.centroid

    # -------------------------
    # Get Nearby locations (10 km)
    # -------------------------
    nearby_locations_qs = (
        Location.objects.annotate(centroid=Centroid("geometry"))
        .filter(centroid__distance_lte=(ref_point, D(m=10000)))
        .exclude(id=location.id)
    )

    def s(v):
        return v if v is not None else ""

    nearby_locations = [
        {
            "id": loc.id,
            "name": s(loc.name),
            "wikiname": s(getattr(loc, "wikiname", "")),
            "wikislug": s(getattr(loc, "wikislug", "")),
            "opened": s(getattr(loc, "opened", "")),
            "closed": s(getattr(loc, "closed", "")),
            "media_url": getattr(loc, "media_url", None),
            "notes": s(getattr(loc, "notes", "")),
            "st_x": loc.centroid.x if getattr(loc, "centroid", None) else None,
            "st_y": loc.centroid.y if getattr(loc, "centroid", None) else None,
        }
        for loc in nearby_locations_qs
    ]

    base_location = {
        "id": location.id,
        "name": s(location.name),
        "wikiname": s(getattr(location, "wikiname", "")),
        "wikislug": s(getattr(location, "wikislug", "")),
        "opened": s(getattr(location, "opened", "")),
        "closed": s(getattr(location, "closed", "")),
        "media_url": getattr(location, "media_url", None),
        "notes": s(getattr(location, "notes", "")),
        "st_x": location.geometry.centroid.x if getattr(location, "geometry", None) else None,
        "st_y": location.geometry.centroid.y if getattr(location, "geometry", None) else None,
        "photo_urls": [
            _brmsra_photo_url(reference_number)
            for reference_number in location.brmphotos.order_by(
                "reference_number"
            ).values_list("reference_number", flat=True)
        ],
    }

    # -------------------------
    # Nearby ELRs by centroid (10 km)
    # -------------------------
    nearby_elrs_qs = ELR.objects.annotate(centroid=Centroid("geometry")).filter(
        centroid__distance_lte=(ref_point, D(m=10000))
    )

    nearby_elrs = []
    for elr in nearby_elrs_qs:
        gj = elr.geojson
        if isinstance(gj, dict) and gj.get("features"):
            nearby_elrs.append(gj)

    # print(nearby_elrs)

    # -------------------------
    # Build Folium map
    # -------------------------
    map_html = create_folium_map(
        elrs=nearby_elrs,
        locations=nearby_locations,
        base_location=base_location,
    )
    return map_html


def routes(request):
    errors = None
    items_per_page = 60

    # Load selection criteria from session if available, fallback to form data otherwise
    if request.method == "POST":
        selection_criteria = RouteSelectionForm(request.POST)
        if selection_criteria.is_valid():
            # Save criteria to session
            request.session["route_selection_criteria"] = request.POST.dict()
            return redirect(request.path_info)
    else:
        # Initialize form with session-stored data or empty
        form_data = request.session.get("route_selection_criteria", None)
        selection_criteria = RouteSelectionForm(form_data)

    # Default to all routes if no valid selection criteria
    queryset = Route.objects.all().order_by("name")

    if selection_criteria.is_valid():
        cleandata = selection_criteria.cleaned_data
        query = Q()

        if "name" in cleandata and cleandata["name"]:
            query &= Q(name__icontains=cleandata["name"])
        if "owner_operators" in cleandata and cleandata["owner_operators"]:
            query &= Q(owneroperators=cleandata["owner_operators"].pk)
        if "categories" in cleandata and cleandata["categories"]:
            query &= Q(categories=cleandata["categories"])

        # Filter the queryset only if query conditions are set
        if query:
            queryset = Route.objects.filter(query).distinct().order_by("name")
    else:
        errors = selection_criteria.errors

    queryset = pagination(request, queryset, items_per_page)

    context = {
        "selection_criteria": selection_criteria,
        "errors": errors,
        "queryset": queryset,
        "object_type": "Routes",
        "url_name": "locations:route_by_slug",
        "url_arg": "slug",
    }
    return render(request, "locations/lists.html", context)


def route(request, route_id):
    route = get_object_or_404(Route, id=route_id)
    return redirect("locations:route_by_slug", slug=route.slug, permanent=True)


def route_by_slug(request, slug):
    route = Route.objects.get(slug=slug)
    references = route.references.all
    elrs = route.elrs.all
    posts = route.posts.all

    route_events = (
        LocationHistoricEvent.objects.filter(
            object_id=route.id, content_type=route_content_type
        )
        .select_related("event_type")
        .order_by("datefield")
    )

    events_json = events_timeline(route_events) if route_events.exists() else None

    context = {
        "route": route,
        "route_events": route_events,
        "elrs": elrs,
        "posts": posts,
        "references": references,
        "timeline_json": events_json,
    }
    return render(request, "locations/route.html", context)

def route_map(request, slug):
    return _route_map_common(request, slug, timeline=False)

def route_timeline(request, slug):
    return _route_map_common(request, slug, timeline=True)

def _route_map_common(request, slug, timeline=False):

    route = Route.objects.get(slug=slug)

    locations = fetch_route_locations(route) or []

    elrs = list(
        route.elrs.values("id", "geojson")
    )

    elrs = [
        elr
        for elr in elrs
        if elr["geojson"] and elr["geojson"].get("features")
    ]

    map_html = None
    if locations or elrs:
        map_html = create_folium_map(
            elrs=elrs,
            locations=locations,
            timeline=timeline,
        )

    context = {
        "map": map_html,
        "route": route,
        "elrs": route.elrs.all(),
        "title": route.name,
    }

    return render(request, "locations/folium_map.html", context)

def events_timeline(events_in):
    events_out = []
    count = 0

    for event in events_in:
        if event.datefield:
            count += 1

            # 1. Determine the name of the object (Route or Location)
            obj = event.content_object
            obj_name = "Unknown"

            if isinstance(obj, Route):
                obj_name = obj.name
            elif isinstance(obj, Location):
                obj_name = obj.name
            # If you have ELRs in here too:
            elif hasattr(obj, "itemLabel"):
                obj_name = obj.itemLabel

            # 2. Format the content for Vis-Timeline
            # This combines the Object Name and the Event Description
            timeline_content = f"<strong>{obj_name}</strong>: {event.description}"

            # 3. Build the Vis-JS compliant dictionary
            event_dict = {
                "id": count,
                "content": timeline_content,
                "start": event.datefield.isoformat(),
                "type": "point",  # Note: Vis-JS uses 'type', not 'event.type'
                "title": f"Exact Date: {event.displaydate}",  # Shows on hover
            }
            events_out.append(event_dict)

    return json.dumps(events_out)


def route_storymap(request, slug):

    from storymaps.views import get_wikipedia_summary

    storymap_json = None
    route = Route.objects.get(slug=slug)

    if routemaps := route.wikipedia_routemaps.all():

        sql = """
            WITH ranked_locations AS (
                SELECT 
                    a."id", 
                    a."wikiname", 
                    a."wikislug", 
                    a."name",
                    a."notes",
                    ST_Y(ST_CENTROID(a.geometry)) AS "st_y",
                    ST_X(ST_CENTROID(a.geometry)) AS "st_x",
                    a."media_caption",
                    a."media_credit",
                    a."media_url",
                    b."loc_no",
                    ROW_NUMBER() OVER (PARTITION BY a."id" ORDER BY b."loc_no") AS rank
                FROM "locations_location" AS a
                INNER JOIN "locations_routelocation" AS b
                    ON a."id" = b."location_fk_id"
                WHERE a."geometry" IS NOT NULL 
                    AND b."routemap_id" = %s
            )
            SELECT *
            FROM ranked_locations
            WHERE rank = 1
            ORDER BY "loc_no";

        """

        if slide_locations := execute_sql(sql, [routemaps[0].id]):
            header_title = route.name or None

            # If the route has notes, show these on the first page, otherwise show the wikipage
            if route.notes:
                header_text = route.notes
            elif route.wikipedia_slug is not None:
                pagename = route.wikipedia_slug.replace("_", " ")
                wikipage = urllib.parse.unquote(
                    pagename, encoding="utf-8", errors="replace"
                )
                url = f"https://en.wikipedia.org/wiki/{wikipage}"
                header_text = get_wikipedia_summary(url)

            storymap_json = generate_storymap(request,
                header_title, header_text, slide_locations
            )

    return render(request, "locations/storymap.html", {"storymap_json": storymap_json})

    # def route_storymap(request, slug):

    from storymaps.views import get_wikipedia_summary

    storymap_json = None
    route = Route.objects.get(slug=slug)

    def build_leaflet_route_storymap_payload(
        header_title, header_text, slide_locations
    ):
        header_text = header_text or None
        first_slide = {
            "type": "overview",
            "headline": header_title,
            "text": header_text,
            "media_url": None,
            "media_caption": None,
            "media_credit": None,
            "lat": None,
            "lon": None,
            "zoom": None,
        }

        slide_payload = [first_slide]
        bounds = [None, None, None, None]

        for location in slide_locations:
            lat = location.get("st_y")
            lon = location.get("st_x")
            if lat is not None and lon is not None:
                if bounds[0] is None or lat < bounds[0]:
                    bounds[0] = lat
                if bounds[1] is None or lon < bounds[1]:
                    bounds[1] = lon
                if bounds[2] is None or lat > bounds[2]:
                    bounds[2] = lat
                if bounds[3] is None or lon > bounds[3]:
                    bounds[3] = lon

            slide_text = ""
            wikislug = location.get("wikislug")
            if wikislug:
                wikipage = urllib.parse.unquote(
                    wikislug.replace("_", " "), encoding="utf-8", errors="replace"
                )
                slide_text = (
                    get_wikipedia_summary(f"https://en.wikipedia.org/wiki/{wikipage}")
                    or ""
                )

            slide_payload.append(
                {
                    "type": "location",
                    "headline": location.get("name") or location.get("wikiname"),
                    "text": slide_text,
                    "media_url": location.get("media_url"),
                    "media_caption": location.get("media_caption"),
                    "media_credit": location.get("media_credit"),
                    "lat": lat,
                    "lon": lon,
                    "zoom": 12,
                }
            )

        bounds_payload = None
        if bounds[0] is not None:
            bounds_payload = [[bounds[0], bounds[1]], [bounds[2], bounds[3]]]

        return {
            "attribution": "© OpenStreetMap contributors",
            "tiles": {
                "url": settings.MAP_TILE_URL,
                "attribution": settings.MAP_TILE_ATTRIBUTION,
            },
            "slides": slide_payload,
            "bounds": bounds_payload,
        }

    if routemaps := route.wikipedia_routemaps.all():

        sql = """
            WITH ranked_locations AS (
                SELECT 
                    a."id", 
                    a."wikiname", 
                    a."wikislug", 
                    a."name",
                    ST_Y(ST_CENTROID(a.geometry)) AS "st_y",
                    ST_X(ST_CENTROID(a.geometry)) AS "st_x",
                    a."media_url",
                    b."loc_no",
                    ROW_NUMBER() OVER (PARTITION BY a."id" ORDER BY b."loc_no") AS rank
                FROM "locations_location" AS a
                INNER JOIN "locations_routelocation" AS b
                    ON a."id" = b."location_fk_id"
                WHERE a."geometry" IS NOT NULL 
                    AND b."routemap_id" = %s
            )
            SELECT *
            FROM ranked_locations
            WHERE rank = 1
            ORDER BY "loc_no";

        """

        if slide_locations := execute_sql(sql, [routemaps[0].id]):
            header_title = route.name or None

            # If the route has notes, show these on the first page, otherwise show the wikipage
            if route.notes:
                header_text = route.notes
            elif route.wikipedia_slug is not None:
                pagename = route.wikipedia_slug.replace("_", " ")
                wikipage = urllib.parse.unquote(
                    pagename, encoding="utf-8", errors="replace"
                )
                url = f"https://en.wikipedia.org/wiki/{wikipage}"
                header_text = get_wikipedia_summary(url)

            slides_payload = build_leaflet_route_storymap_payload(
                header_title, header_text, slide_locations
            )
        else:
            slides_payload = None
    else:
        slides_payload = None

    return render(
        request,
        "storymaps/newstorymap.html",
        {"slides_payload": json.dumps(slides_payload) if slides_payload else None},
    )


class ClosedLinesRegionSelectView(RegionSelectView):
    redirect_view_name = "locations:map_closed_lines"


class RegionalMapSelectView(RegionSelectView):
    redirect_view_name = "locations:regional_map"


def regional_map(request, geo_area):
    bounds_sql = """
        SELECT
            ST_XMin(geometry) AS west,
            ST_YMin(geometry) AS south,
            ST_XMax(geometry) AS east,
            ST_YMax(geometry) AS north
        FROM public."locations_ukarea"
        WHERE "ITL121NM" = %s;
    """
    region_bounds = execute_sql(bounds_sql, [geo_area])
    bounds = region_bounds[0]
    west, south, east, north = (
        bounds["west"],
        bounds["south"],
        bounds["east"],
        bounds["north"],
    )

    elrs_sql = """
        SELECT geojson
        FROM public."locations_elr"
        WHERE ST_Intersects(
            ST_GeomFromGeoJSON((geojson->'features'->0->'geometry')::text),
            ST_MakeEnvelope(%s, %s, %s, %s, 4326)
       )
    """

    elrs = execute_sql(elrs_sql, [west, south, east, north])

    for elr in elrs:
        if isinstance(elr.get("geojson"), str):
            elr["geojson"] = json.loads(elr["geojson"])

    locations_sql = """
        SELECT
            a."id", a."wikiname", a."wikislug", a."name",
            ST_Y(ST_CENTROID(a.geometry)),
            ST_X(ST_CENTROID(a.geometry)),
            a."media_url"
        FROM public."locations_location" AS a
        JOIN (
            SELECT ST_MakeEnvelope(%s, %s, %s, %s, 4326) AS geometry
        ) AS b
        ON ST_Intersects(a.geometry, b.geometry);
    """

    locations = execute_sql(locations_sql, [west, south, east, north])

    import timeit
    start_time = timeit.default_timer()
    map_html = None
    if locations or elrs:
        map_html = create_folium_map(elrs, locations, timeline=False)

    end_time = timeit.default_timer()
    print(f"Time taken to create map: {end_time - start_time}")

    title = f"UK {geo_area} Region"
    context = {"map": map_html, "title": title}
    return render(request, "locations/folium_map.html", context)

def southern_railways_area_map(request):

    elrs_sql = """
        SELECT geojson
        FROM public."locations_elr"
        WHERE ST_Intersects(
            ST_GeomFromGeoJSON((geojson->'features'->0->'geometry')::text),
            ST_MakeEnvelope(
                -4.937,   -- Padstow longitude (west boundary)
                -90.0,    -- South Pole (south boundary)
                180.0,    -- eastern limit
                51.517,   -- Holborn Viaduct latitude (north boundary)
                4326
            )
        )
    """
    elrs = execute_sql(elrs_sql, [])

    for elr in elrs:
        if isinstance(elr.get("geojson"), str):
            elr["geojson"] = json.loads(elr["geojson"])

    locations_sql = """
        SELECT
            a."id",
            a."name",
            a."wikiname",
            a."wikislug",
            a."disused_stations_slug",
            a."postcode",
            a."atcocode",
            a."tiploccode",
            a."crscode",
            a."easting",
            a."northing",
            '' AS "opened",
            '' AS "closed",
            a."media_url",
            a."notes",
            ST_X(ST_CENTROID(a.geometry)) AS "st_x",
            ST_Y(ST_CENTROID(a.geometry)) AS "st_y"
        FROM public."locations_location" AS a
        JOIN (
            SELECT ST_MakeEnvelope(
                    -4.937,   -- Padstow longitude (west boundary)
                    -90.0,    -- South Pole (south boundary)
                    180.0,    -- eastern limit
                    51.517,   -- Holborn Viaduct latitude (north boundary)
                    4326
                ) AS geometry
        ) AS b
        ON ST_Intersects(a.geometry, b.geometry);
    """

    locations = execute_sql(locations_sql, [])
    if locations:
        photo_references = (
            BRMPhotos.objects.filter(
                location_id__in=[location["id"] for location in locations]
            )
            .order_by("reference_number")
            .values_list("location_id", "reference_number")
        )
        photo_urls_by_location = {}
        for location_id, reference_number in photo_references:
            photo_urls_by_location.setdefault(location_id, []).append(
                _brmsra_photo_url(reference_number)
            )
        for location in locations:
            location["photo_urls"] = photo_urls_by_location.get(location["id"], [])
            location["nls_url"], location["nls_url_1944_1973"] = _nls_map_urls(
                location["st_y"], location["st_x"]
            )

    import timeit
    start_time = timeit.default_timer()
    map_html = None
    if locations or elrs:
        map_html = create_folium_map(
            elrs,
            locations,
            timeline=False,
            highlight_locations_on_click=True,
            location_details_on_click=True,
            initial_center=(-1.8, 51.07),
            initial_zoom=8,
        )

    end_time = timeit.default_timer()
    print(f"Time taken to create map: {end_time - start_time}")

    title = f"Southern Railways Area Map"
    context = {"map": map_html, "title": title}
    return render(request, "locations/folium_map.html", context)

def elrs(request):
    errors = None
    items_per_page = 60

    # Load selection criteria from session if available, or use empty data on first load
    if request.method == "POST":
        selection_criteria = ELRSelectForm(request.POST)
        if selection_criteria.is_valid():
            # Save criteria to session
            request.session["elr_selection_criteria"] = request.POST.dict()
            return redirect(request.path_info)
    else:
        # Initialize form with session-stored data or empty if none available
        form_data = request.session.get("elr_selection_criteria", None)
        selection_criteria = ELRSelectForm(form_data)

    # Default queryset for all ELRs
    queryset = ELR.objects.order_by("itemAltLabel").only("itemLabel", "itemAltLabel")

    if selection_criteria.is_valid():
        # Build the queryset based on valid selection criteria
        queryset = elrs_query_build(selection_criteria.cleaned_data)
    else:
        errors = selection_criteria.errors

    queryset = pagination(request, queryset, items_per_page)

    context = {
        "selection_criteria": selection_criteria,
        "errors": errors,
        "queryset": queryset,
        "object_type": "ELRs",
        "url_name": "locations:elr_map",
    }

    return render(request, "locations/lists.html", context)


def elrs_query_build(selection_criteria):

    conditions = Q()
    cleandata = selection_criteria

    if "itemAltLabel" in cleandata and cleandata["itemAltLabel"]:
        conditions &= Q(itemAltLabel__icontains=cleandata["itemAltLabel"])

    if "itemLabel" in cleandata and cleandata["itemLabel"]:
        conditions &= Q(itemLabel__icontains=cleandata["itemLabel"])

    queryset = (
        ELR.objects.filter(conditions)
        .order_by("itemAltLabel")
        .only("itemLabel", "itemAltLabel")
    )

    return queryset


def elr_map(request, elr_id):
    elr = ELR.objects.get(id=elr_id)

    if elr.geojson and len(elr.geojson["features"]) > 0:
        elrs = [elr.geojson]

        sql = """
        SELECT a."id", a."wikiname", a."wikislug", a."name",
        ST_Y(ST_CENTROID(a.geometry)), ST_X(ST_CENTROID(a.geometry)), a."media_url", b."itemAltLabel", b."itemLabel"
        FROM "locations_location" AS a
        INNER JOIN "locations_elrlocation" AS c ON a."id" = c."location_fk_id"
        INNER JOIN "locations_elr" AS b ON c."elr_fk_id" = b."id"
        WHERE b."id" = %s;
        """
        locations = execute_sql(sql, [elr_id])

        title = f"{elr.itemAltLabel}: {elr.itemLabel}"
        map_html = create_folium_map(elrs, locations)
    else:
        map_html = None
        title = None

    context = {"map": map_html, "title": title, "elrs": None}
    return render(request, "locations/folium_map.html", context)


def elr_storymap(request, elr_id):
    elr = ELR.objects.get(id=elr_id)

    sql = """ 
    SELECT a."wikiname", a."wikislug", a."opened", a."closed", a."name",
        ST_Y(ST_CENTROID(a.geometry)), 
        ST_X(ST_CENTROID(a.geometry)),
        a."media_caption",
        a."media_credit",
        a."media_url",
        c."distance"
    FROM "locations_location" AS a 
    INNER JOIN "locations_elrlocation" AS c ON a."id" = c."location_fk_id"
    INNER JOIN "locations_elr" AS b ON c."elr_fk_id" = b."id"
    WHERE b."id" = %s
    ORDER BY c."distance";
    """
    storymap_json = None

    if slide_locations := execute_sql(sql, [elr_id]):
        header_title = f"{elr.itemAltLabel}: {elr.itemLabel}"

        # If the elr has some notes
        header_text = ""
        storymap_json = generate_storymap(header_title, header_text, slide_locations)
    return render(request, "locations/storymap.html", {"storymap_json": storymap_json})


def elr_display_osmdata(request, elr_id):
    # This function was intended to strip out all the coordinates on an ELR from the geojson linestrings and sort them into order to form a single linestring. However, this tends not to work as an ELR may have a branch, making it impossible for the maths functions to know which is the next coordinate to the current one (as there are two). Also an ELR may have an error in the Geodata such as the WCML from Euston which has a linestring around Oxford.

    import math

    elr = ELR.objects.get(id=elr_id)

    elrs = [osm_elr_fetch(elr.itemAltLabel, None)]
    elr = elrs[0]

    # Extracting line geometries from the GeoJSON features
    extracted_coords_list = []
    for feature in elr["features"]:
        for coordinate_pair in feature["geometry"]["coordinates"]:
            # for coordinate_pair in geojson_coordinate_list:
            extracted_coords_list.append(coordinate_pair)


    # Haversine distance calculation function
    def distance(coord1, coord2):
        lat1, lon1 = coord1
        lat2, lon2 = coord2
        R = 6371  # Radius of Earth in kilometers
        dlat = math.radians(lat2 - lat1)
        dlon = math.radians(lon2 - lon1)
        a = (
            math.sin(dlat / 2) ** 2
            + math.cos(math.radians(lat1))
            * math.cos(math.radians(lat2))
            * math.sin(dlon / 2) ** 2
        )
        c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
        return R * c

    # Function to calculate the distance range in km for latitudes and longitudes
    def get_coordinate_ranges(coords):
        longitudes = [coord[0] for coord in coords]
        latitudes = [coord[1] for coord in coords]

        lon_range_deg = max(longitudes) - min(longitudes)
        lat_range_deg = max(latitudes) - min(latitudes)

        # Convert latitude range to kilometers (1 degree latitude ≈ 111 km)
        lat_range_km = lat_range_deg * 111

        # Find average latitude to compute distance of 1 degree longitude in kilometers
        avg_latitude = sum(latitudes) / len(latitudes)
        lon_range_km = lon_range_deg * 111 * math.cos(math.radians(avg_latitude))

        return lon_range_km, lat_range_km

    # Rough sorting by the axis with the largest range in km
    def rough_sort(coords):
        lon_range, lat_range = get_coordinate_ranges(coords)

        if lon_range > lat_range:
            # Sort by longitude if its distance range is greater
            return sorted(coords, key=lambda x: x[0])
        else:
            # Otherwise, sort by latitude
            return sorted(coords, key=lambda x: x[1])

    # Nearest-neighbor sorting with a rough sort first
    def sort_by_proximity(coords):
        # Step 1: Rough sort by the axis with the largest range in distance (km)
        coords = rough_sort(coords)

        # Step 2: Nearest-neighbor sorting
        sorted_coords = [coords.pop(0)]  # Start from the first coordinate
        while coords:
            last_point = sorted_coords[-1]
            next_point = min(coords, key=lambda x: distance(last_point, x))
            sorted_coords.append(next_point)
            coords.remove(next_point)

        return sorted_coords

    # Sort the coordinates by proximity
    sorted_coords = sort_by_proximity(extracted_coords_list)

    geojson_feature = {
        "type": "Feature",
        "geometry": {"type": "LineString", "coordinates": sorted_coords},
        "properties": {},
    }

    output_file = "modified_geojson.txt"
    with open(output_file, "w") as file:
        json.dump(geojson_feature, file, separators=(",", ":"))

    title = f"{elr.itemAltLabel}: {elr.itemLabel}"

    features = [
        geojson_feature
    ]  # The webpage expects a list of features whereas we have just one here which we put in a list

    context = {"elr": features, "title": title}
    return render(request, "locations/elr_display_osmdata.html", context)


def elr_history(request, elr_id):
    # Function under development. Aims to show route sections over time
    elr = ELR.objects.get(id=elr_id)

    route_sections = RouteSection.objects.filter(routesectionelr__elr_fk=elr)

    if elr.geojson and len(elr.geojson["features"]) > 0:
        elrs = []
        elrs.append(elr.geojson)

        sql = """
        SELECT a."wikiname", a."wikislug", a."opened", a."closed", a."name",
        ST_Y(ST_CENTROID(a.geometry)), ST_X(ST_CENTROID(a.geometry)), a."media_url", b."itemAltLabel", b."itemLabel"
        FROM "locations_location" AS a
        INNER JOIN "locations_elrlocation" AS c ON a."id" = c."location_fk_id"
        INNER JOIN "locations_elr" AS b ON c."elr_fk_id" = b."id"
        WHERE b."id" = %s;
        """
        locations = execute_sql(sql, [elr_id])

        title = f"{elr.itemAltLabel}: {elr.itemLabel}"
        map_html = folium_map_geojson(elrs, locations)
    else:
        map_html = None
        title = None

    context = {"map": map_html, "title": title}
    return render(request, "locations/folium_historymap.html", context)


class HeritageSiteListView(ListView):
    model = HeritageSite
    queryset = HeritageSite.objects.order_by("country", "type", "name").exclude(
        name="N/A"
    )


def heritage_site(request, heritage_site_id):
    heritage_site = HeritageSite.objects.get(id=heritage_site_id)
    context = {"heritage_site": heritage_site}
    return render(request, "locations/heritage_site.html", context)


class VisitListView(ListView):
    model = Visit


@login_required
def visit(request, visit_id):
    visit = Visit.objects.get(id=visit_id)
    images = Reference.objects.filter(visit=visit_id).order_by("id")
    paginator = Paginator(images, 20)
    page = request.GET.get("page")
    try:
        images = paginator.page(page)
    except PageNotAnInteger:
        # If page is not an integer deliver the first page
        images = paginator.page(1)
    except EmptyPage:
        # If page is out of range deliver last page of results
        images = paginator.page(paginator.num_pages)

    context = {"visit": visit, "images": images}
    return render(request, "maps/visit.html", context)


# class MapClosedLines(TemplateView):

#     template_name = "locations/folium_map.html"

#     def get_context_data(self, **kwargs):
#         geo_area = self.kwargs["geo_area"]

#         sql = """SELECT ST_Y(ST_CENTROID(geometry)), ST_X(ST_CENTROID(geometry)) FROM public."locations_ukarea" WHERE "ITL121NM" = %s;"""
#         centroid = execute_sql_nofieldnames(sql, [geo_area])

#         basemap = folium.Map(
#             centroid[0],
#             zoom_start=10,
#             tiles="cartodb positron",
#             prefer_canvas=True,
#             height=500,
#         )
#         marker_cluster = MarkerCluster().add_to(basemap)

#         sql = """
#         SELECT a."name", NULL, ST_Y(ST_CENTROID(a.geometry)), ST_X(ST_CENTROID(a.geometry)), ST_AsGeoJSON(a.geometry)
#         FROM
#         public."locations_routes_geo_closed" AS a JOIN public."locations_ukarea" as b
#         ON ST_WITHIN(a.geometry, b.geometry)
#         WHERE b."ITL121NM" = %s ;
#         """
#         results = execute_sql_nofieldnames(sql, [geo_area])

#         map_points(results, marker_cluster, basemap)

#         figure = folium.Figure()
#         basemap.add_to(figure)
#         figure.render()
#         return {"map": figure, "title": geo_area}


# def calculate_centroid(coordinates):
#     total_x = total_y = 0
#     num_points = len(coordinates)

#     # Calculate the centroid using the mean of x and y coordinates
#     for point in coordinates:
#         total_x += point[0]
#         total_y += point[1]

#     centroid_x = total_x / num_points
#     centroid_y = total_y / num_points

#     return centroid_x, centroid_y


class Trackmap(TemplateView):
    template_name = "locations/folium_map.html"

    def get_context_data(self, **kwargs):

        file = "D:\Data\TPAM\ElhamValleyRailway.geojson"

        try:
            with open(file, "r") as f:
                geojson_data = json.load(f)
        except FileNotFoundError:
            print(f"Error: File '{file}' not found.")
        except Exception as e:
            print("An error occurred while loading the GeoJSON file:", e)

        # Accumulate LineString coordinates
        line_coordinates = []

        # Iterate over features
        for feature in geojson_data["features"]:
            if feature["geometry"]["type"] == "LineString":
                line_coordinates.extend(feature["geometry"]["coordinates"])

        # Calculate centroid for all LineString features combined
        centroid_x, centroid_y = calculate_centroid(line_coordinates)

        m = folium.Map(
            [centroid_y, centroid_x],
            height=500,
            zoom_start=12,
            prefer_canvas=True,
        )

        folium.TileLayer("openstreetmap", name="OpenStreet Map").add_to(m)

        folium.TileLayer(
            "http://{s}.tiles.openrailwaymap.org/standard/{z}/{x}/{y}.png",
            attr='<a href="https://www.openstreetmap.org/copyright">© OpenStreetMap contributors</a>, \
            Style: <a href="http://creativecommons.org/licenses/by-sa/2.0/">CC-BY-SA 2.0</a> \
            <a href="http://www.openrailwaymap.org/">OpenRailwayMap</a> and OpenStreetMap',
            min_zoom=12,
            max_zoom=19,
        ).add_to(m)

        # Iterate over features
        for feature in geojson_data["features"]:
            geometry = feature.get("geometry")
            properties = feature.get("properties")

            # Check if geometry and properties are not None
            if geometry and properties:
                feature_name = properties.get("name") or None

            # Add GeoJson with popup if feature_id is not None
            if geometry:
                folium.GeoJson(data=geometry, tooltip=feature_name).add_to(m)

        figure = folium.Figure()
        m.add_to(figure)
        figure.render()
        return {"map": figure, "title": f"Map of file {file}"}

def southern_railways_area_map_nopython(request):
    return render(request, "locations/southern_railways_area_map_nopython.html")