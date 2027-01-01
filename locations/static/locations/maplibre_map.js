(async function () {
                const currentScript = document.currentScript;
                const mapId = currentScript && currentScript.dataset.mapId;
                if (!mapId) {
                    throw new Error("Map container ID was not provided");
                }
                const mapContainer = document.getElementById(mapId);
                if (!mapContainer) {
                    throw new Error("Map container was not found");
                }
                mapContainer.style.setProperty(
                    "--map-width",
                    mapContainer.dataset.mapWidth
                );
                mapContainer.style.setProperty(
                    "--map-height",
                    mapContainer.dataset.mapHeight
                );
                const dataElement = document.getElementById(mapId + "-data");
                let data;
                if (dataElement) {
                    data = JSON.parse(dataElement.textContent);
                } else {
                    const dataUrl = currentScript.dataset.mapDataUrl;
                    if (!dataUrl) {
                        throw new Error("Map data element or URL was not provided");
                    }
                    const response = await fetch(dataUrl, {cache: "no-store"});
                    if (!response.ok) {
                        throw new Error("Failed to load map data: " + response.status);
                    }
                    data = await response.json();
                }
                const map = new maplibregl.Map({
                    container: mapId,
                    style: "https://tiles.openfreemap.org/styles/liberty",
                    center: data.initial_center || [-0.1276, 51.5072],
                    zoom: data.initial_zoom || 13,
                    attributionControl: true
                });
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
                lightboxCloseButton.addEventListener("click", function () {
                    photoLightbox.close();
                });
                photoLightbox.addEventListener("click", function (event) {
                    if (event.target === photoLightbox) photoLightbox.close();
                });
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
                locationDetailsCloseButton.addEventListener("click", function () {
                    locationDetailsDialog.close();
                });
                const locationDetailsTitle = document.createElement("h2");
                const locationDetailsContent = document.createElement("div");
                locationDetailsDialog.appendChild(locationDetailsCloseButton);
                locationDetailsDialog.appendChild(locationDetailsTitle);
                locationDetailsDialog.appendChild(locationDetailsContent);
                document.body.appendChild(locationDetailsDialog);

                function openLocationDetails(locationId) {
                    const details = data.location_details[String(locationId)];
                    if (!details) return;

                    locationDetailsTitle.textContent =
                        details.name || details.wikiname || "Location details";
                    locationDetailsContent.replaceChildren();

                    if (details.media_url) {
                        const image = document.createElement("img");
                        image.src = details.media_url;
                        image.alt = locationDetailsTitle.textContent;
                        locationDetailsContent.appendChild(image);
                    }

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
                    fields.forEach(function (field) {
                        if (field[1] === null || field[1] === undefined || field[1] === "") {
                            return;
                        }
                        const detail = document.createElement("p");
                        const label = document.createElement("strong");
                        label.textContent = field[0] + ": ";
                        detail.appendChild(label);
                        detail.appendChild(
                            document.createTextNode(String(field[1]))
                        );
                        locationDetailsContent.appendChild(detail);
                    });

                    if (details.notes) {
                        const notesHeading = document.createElement("h3");
                        notesHeading.textContent = "Notes";
                        const notes = document.createElement("div");
                        notes.className = "location-detail-notes";
                        notes.textContent = details.notes;
                        locationDetailsContent.appendChild(notesHeading);
                        locationDetailsContent.appendChild(notes);
                    }

                    const links = [];
                    if (details.wikislug) {
                        links.push([
                            "Wikipedia",
                            "https://en.wikipedia.org/wiki/" +
                                encodeURIComponent(details.wikislug)
                        ]);
                    }
                    if (details.disused_stations_slug) {
                        links.push([
                            "Disused Stations Website",
                            "http://disused-stations.org.uk/" +
                                details.disused_stations_slug
                        ]);
                    }
                    if (details.nls_url) {
                        links.push(["NLS Map 1900 Series", details.nls_url]);
                    }
                    if (details.nls_url_1944_1973) {
                        links.push([
                            "NLS Map 1944-1973 Series",
                            details.nls_url_1944_1973
                        ]);
                    }
                    if (links.length) {
                        const linkList = document.createElement("div");
                        linkList.className = "location-detail-links";
                        links.forEach(function (linkInfo) {
                            const link = document.createElement("a");
                            link.href = linkInfo[1];
                            link.target = "_blank";
                            link.rel = "noopener noreferrer";
                            link.textContent = linkInfo[0];
                            linkList.appendChild(link);
                        });
                        locationDetailsContent.appendChild(linkList);
                    }

                    locationDetailsDialog.showModal();
                }

                mapContainer.addEventListener("click", function (event) {
                    const link = event.target.closest
                        ? event.target.closest(".location-details-link")
                        : null;
                    if (!link || !mapContainer.contains(link)) return;
                    event.preventDefault();
                    openLocationDetails(link.getAttribute("data-location-id"));
                });

                function openPhotoLightbox(photoUrl, index) {
                    lightboxImage.src = photoUrl;
                    lightboxImage.alt = "Archive photo " + (index + 1);
                    const photoIdMatch = photoUrl.match(
                        /\/(\d+)\/(\d+)\.jpg(?:[?#].*)?$/i
                    );
                    if (
                        photoIdMatch &&
                        photoIdMatch[1].length === 3 &&
                        photoIdMatch[2].length === 3
                    ) {
                        buyItLink.href =
                            "https://southern-railways-archive.com/product/" +
                            photoIdMatch[1] + photoIdMatch[2] + "/";
                        buyItLink.hidden = false;
                    } else {
                        buyItLink.removeAttribute("href");
                        buyItLink.hidden = true;
                    }
                    photoLightbox.showModal();
                }

                let photoStrip = null;
                function renderPhotoGallery(photoUrls, ariaLabel) {
                    if (photoStrip) photoStrip.remove();
                    photoStrip = null;
                    if (!Array.isArray(photoUrls) || !photoUrls.length) return;

                    photoStrip = document.createElement("div");
                    photoStrip.className = "location-photo-gallery";
                    photoStrip.setAttribute("aria-label", ariaLabel);
                    const photoBar = document.createElement("div");
                    photoBar.className = "location-photo-gallery-bar";
                    photoBar.style.width = (photoUrls.length * 220) + "px";
                    photoUrls.forEach(function (photoUrl, index) {
                        const tile = document.createElement("button");
                        tile.type = "button";
                        tile.className = "location-photo-gallery-tile";
                        tile.setAttribute(
                            "aria-label",
                            "View photo " + (index + 1)
                        );
                        tile.addEventListener("click", function () {
                            openPhotoLightbox(photoUrl, index);
                        });
                        tile.style.backgroundImage =
                            "url(" + JSON.stringify(photoUrl) + ")";
                        photoBar.appendChild(tile);
                    });
                    photoStrip.appendChild(photoBar);
                    mapContainer.appendChild(photoStrip);
                }
                renderPhotoGallery(
                    data.base_location_photos,
                    "Base location photos"
                );
                if (data.bounds && !data.initial_center) {
                    map.fitBounds(data.bounds, {
                        padding: 40,
                        maxZoom: 14,
                        animate: false
                    });
                }
                map.addControl(new maplibregl.NavigationControl());
                map.addControl(new maplibregl.ScaleControl());
                map.on("error", function (event) {
                    console.error("MapLibre map error:", event.error);
                });

                map.on("load", function () {
                    if (data.routes.features.length) {
                        map.addSource("routes", { type: "geojson", data: data.routes });
                        map.addLayer({
                            id: "routes-line",
                            type: "line",
                            source: "routes",
                            paint: {
                                "line-color": "#c94f1a",
                                "line-width": 3,
                                "line-opacity": 0.7
                            }
                        });
                        // map.on("mouseenter", "routes-line", function () {
                        //     map.getCanvas().style.cursor = "pointer";
                        //     map.setPaintProperty("routes-line", "line-color", "yellow");
                        //     map.setPaintProperty("routes-line", "line-width", 6);
                        // });
                        // map.on("mouseleave", "routes-line", function () {
                        //     map.getCanvas().style.cursor = "";
                        //     map.setPaintProperty("routes-line", "line-color", "#c94f1a");
                        //     map.setPaintProperty("routes-line", "line-width", 3);
                        // });
                    }

                    if (data.locations.features.length) {
                        const locationsSource = {
                            type: "geojson",
                            data: data.locations
                        };
                        if (data.highlight_locations_on_click) {
                            locationsSource.promoteId = "id";
                        }
                        map.addSource("locations", locationsSource);
                        map.addLayer({
                            id: "locations-points",
                            type: "circle",
                            source: "locations",
                            paint: {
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
                            }
                        });

                        let selectedLocationId = null;
                        map.on("click", "locations-points", function (event) {
                            const features = map.queryRenderedFeatures(event.point, {
                                layers: ["locations-points"]
                            });
                            if (!features.length) return;
                            const selectedFeature = features[0];
                            if (data.highlight_locations_on_click) {
                                if (selectedLocationId !== null) {
                                    map.setFeatureState(
                                        { source: "locations", id: selectedLocationId },
                                        { selected: false }
                                    );
                                }
                                selectedLocationId = selectedFeature.id;
                                map.setFeatureState(
                                    { source: "locations", id: selectedLocationId },
                                    { selected: true }
                                );
                                map.easeTo({
                                    center: selectedFeature.geometry.coordinates
                                });
                            }
                            const popupHtml = features
                                .map(function (feature) {
                                    return feature.properties.popup_html;
                                })
                                .filter(Boolean)
                                .join("<hr>");
                            new maplibregl.Popup({
                                className: "location-popup",
                                maxWidth: "530px"
                            })
                                .setLngLat(features[0].geometry.coordinates)
                                .setHTML(popupHtml)
                                .addTo(map);
                            if (data.highlight_locations_on_click) {
                                renderPhotoGallery(
                                    data.location_photos[String(selectedFeature.id)] || [],
                                    "Location photos"
                                );
                            }
                        });
                    }

                    if (data.base_location.features.length) {
                        map.addSource("base-location", {
                            type: "geojson",
                            data: data.base_location
                        });
                        map.addLayer({
                            id: "base-location-point",
                            type: "circle",
                            source: "base-location",
                            paint: {
                                "circle-radius": 8,
                                "circle-color": "#D55E00",
                                "circle-stroke-color": "#fff",
                                "circle-stroke-width": 2
                            }
                        });
                        map.on("click", "base-location-point", function (event) {
                            const feature = event.features[0];
                            new maplibregl.Popup({
                                className: "location-popup",
                                maxWidth: "530px"
                            })
                                .setLngLat(feature.geometry.coordinates)
                                .setHTML(feature.properties.popup_html)
                                .addTo(map);
                        });
                    }

                    const layerControlElement = document.createElement("div");
                    layerControlElement.className =
                        "maplibregl-ctrl maplibregl-ctrl-group";
                    const layerControlButton = document.createElement("button");
                    layerControlButton.type = "button";
                    layerControlButton.className = "location-layer-control-button";
                    layerControlButton.textContent = "Layers";
                    layerControlButton.title = "Choose map layers";
                    layerControlButton.setAttribute("aria-label", "Choose map layers");
                    layerControlButton.setAttribute("aria-expanded", "false");
                    const layerMenu = document.createElement("div");
                    layerMenu.className = "location-layer-menu";
                    layerControlButton.addEventListener("click", function () {
                        const isOpen = !layerMenu.classList.contains("is-open");
                        layerMenu.classList.toggle("is-open", isOpen);
                        layerControlButton.setAttribute("aria-expanded", String(isOpen));
                    });
                    layerControlElement.appendChild(layerControlButton);
                    layerControlElement.appendChild(layerMenu);

                    let hasSelectableLayers = false;

                    function addLayerToggle(labelText, layerId) {
                        if (!map.getLayer(layerId)) return;
                        const label = document.createElement("label");
                        label.className = "location-layer-toggle";
                        const checkbox = document.createElement("input");
                        checkbox.type = "checkbox";
                        checkbox.checked = true;
                        checkbox.addEventListener("change", function () {
                                map.setLayoutProperty(
                                    layerId,
                                    "visibility",
                                    checkbox.checked ? "visible" : "none"
                                );
                        });
                        label.appendChild(checkbox);
                        label.appendChild(document.createTextNode(labelText));
                        layerMenu.appendChild(label);
                        hasSelectableLayers = true;
                    }

                    addLayerToggle("Routes", "routes-line");
                    addLayerToggle(
                        "Locations (" + data.locations.features.length + ")",
                        "locations-points"
                    );
                    addLayerToggle("Base location", "base-location-point");
                    if (hasSelectableLayers) {
                        map.addControl({
                                onAdd: function () {
                                    return layerControlElement;
                                },
                                onRemove: function () {
                                    layerControlElement.remove();
                                }
                        }, "top-right");
                    }
                });
            })();
