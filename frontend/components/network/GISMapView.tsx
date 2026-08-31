"use client";

import { useRef, useEffect, useState, useCallback } from "react";
import maplibregl from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";

import type { GISMapViewProps } from "@/types/scenario";

// ---------------------------------------------------------------------------
// Constants
// ---------------------------------------------------------------------------

/** Default zoom level when not specified. */
const DEFAULT_ZOOM = 11;

/** Technology → colour mapping for heat source sites. */
const TECH_COLORS: Record<string, string> = {
    coal_chp: "#d94f4f",
    gas_boiler: "#e0913e",
    biomass_boiler: "#5a9e6f",
    air_source_hp: "#4a8ad4",
    water_source_hp: "#3aafc9",
    ground_source_hp: "#2da68c",
    solar_thermal: "#f2c14e",
    electric_boiler: "#9b6fd4",
    industrial_waste_heat: "#c07a4a",
};

const DEFAULT_PIPE_COLOR = "#4a6fa5";
const DEFAULT_SOURCE_COLOR = "#888888";

// ---------------------------------------------------------------------------
// Helper: compute map center from zone coordinates
// ---------------------------------------------------------------------------

function computeCenter(
    zones: Array<{ lat: number; lon: number }>,
): [number, number] {
    if (zones.length === 0) return [108.9, 34.3]; // Xi'an default.
    const sumLng = zones.reduce((s, z) => s + z.lon, 0);
    const sumLat = zones.reduce((s, z) => s + z.lat, 0);
    return [sumLng / zones.length, sumLat / zones.length];
}

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

/**
 * GISMapView — MapLibre GL JS GIS map overlay for district heating networks.
 *
 * Renders zones as circle markers, pipes as GeoJSON line strings, and heat
 * source sites as coloured markers on an OpenStreetMap-free MapLibre base.
 *
 * Three-tier rendering:
 * - Tier A: Real coordinates → GeoJSON overlay on MapLibre basemap.
 * - Tier B: Pseudo-coordinates → map-like visualization (still renders).
 * - Tier C: No coordinates → caller should fall back to NetworkEditor.
 */
export default function GISMapView({
    zones,
    pipes,
    heatSourceSites,
    center,
    zoom = DEFAULT_ZOOM,
}: GISMapViewProps) {
    const mapContainerRef = useRef<HTMLDivElement>(null);
    const mapRef = useRef<maplibregl.Map | null>(null);
    const [mapReady, setMapReady] = useState(false);

    // -----------------------------------------------------------------------
    // Map initialisation
    // -----------------------------------------------------------------------

    useEffect(() => {
        if (!mapContainerRef.current || mapRef.current) return;

        const mapCenter = center ?? computeCenter(zones);

        const map = new maplibregl.Map({
            container: mapContainerRef.current,
            // Empty style — no external tile server (offline-safe). The map
            // only renders the GeoJSON layers added below.
            style: { version: 8, sources: {}, layers: [] },
            center: mapCenter,
            zoom,
        });

        map.addControl(new maplibregl.NavigationControl(), "top-right");
        map.addControl(new maplibregl.ScaleControl({ unit: "metric" }), "bottom-left");

        map.on("load", () => {
            mapRef.current = map;
            setMapReady(true);
        });

        return () => {
            map.remove();
            mapRef.current = null;
        };
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, []);

    // -----------------------------------------------------------------------
    // Zone markers
    // -----------------------------------------------------------------------

    useEffect(() => {
        const map = mapRef.current;
        if (!map || !mapReady) return;

        // Add zone source + layer if not already present.
        if (!map.getSource("zones-source")) {
            map.addSource("zones-source", {
                type: "geojson",
                data: { type: "FeatureCollection", features: [] },
            });
            map.addLayer({
                id: "zones-layer",
                type: "circle",
                source: "zones-source",
                paint: {
                    "circle-radius": 8,
                    "circle-color": "#4a6fa5",
                    "circle-stroke-color": "#ffffff",
                    "circle-stroke-width": 2,
                    "circle-opacity": 0.85,
                },
            });
        }

        const features = zones.map((z) => ({
            type: "Feature" as const,
            geometry: {
                type: "Point" as const,
                coordinates: [z.lon, z.lat],
            },
            properties: { id: z.id, name: z.name },
        }));

        const source = map.getSource("zones-source") as maplibregl.GeoJSONSource | undefined;
        source?.setData({ type: "FeatureCollection", features });

        // Fit bounds to show all zones.
        if (zones.length > 0) {
            const bounds = new maplibregl.LngLatBounds();
            zones.forEach((z) => bounds.extend([z.lon, z.lat]));
            map.fitBounds(bounds, { padding: 60, maxZoom: 14, duration: 500 });
        }
    }, [zones, mapReady]);

    // -----------------------------------------------------------------------
    // Pipe lines
    // -----------------------------------------------------------------------

    useEffect(() => {
        const map = mapRef.current;
        if (!map || !mapReady) return;

        // Build a zone lookup for coordinate resolution.
        const zoneMap = new Map(zones.map((z) => [z.id, z]));

        const features: GeoJSON.Feature[] = [];

        for (const pipe of pipes) {
            let coordinates: [number, number][];

            if (pipe.geometry && pipe.geometry.length >= 2) {
                // Tier A: explicit geometry.
                coordinates = pipe.geometry;
            } else {
                // Tier B: straight line between zone centroids.
                const from = zoneMap.get(pipe.fromZone);
                const to = zoneMap.get(pipe.toZone);
                if (!from || !to) continue;
                coordinates = [
                    [from.lon, from.lat],
                    [to.lon, to.lat],
                ];
            }

            features.push({
                type: "Feature",
                geometry: { type: "LineString", coordinates },
                properties: { fromZone: pipe.fromZone, toZone: pipe.toZone },
            });
        }

        if (!map.getSource("pipes-source")) {
            map.addSource("pipes-source", {
                type: "geojson",
                data: { type: "FeatureCollection", features: [] },
            });
            map.addLayer({
                id: "pipes-layer",
                type: "line",
                source: "pipes-source",
                paint: {
                    "line-color": DEFAULT_PIPE_COLOR,
                    "line-width": 3,
                    "line-opacity": 0.7,
                },
            });
        }

        const source = map.getSource("pipes-source") as maplibregl.GeoJSONSource | undefined;
        source?.setData({ type: "FeatureCollection", features });
    }, [pipes, zones, mapReady]);

    // -----------------------------------------------------------------------
    // Heat source site markers
    // -----------------------------------------------------------------------

    useEffect(() => {
        const map = mapRef.current;
        if (!map || !mapReady) return;

        const features = heatSourceSites.map((site) => ({
            type: "Feature" as const,
            geometry: {
                type: "Point" as const,
                coordinates: [site.lon, site.lat],
            },
            properties: {
                id: site.id,
                technology: site.technology,
                color: TECH_COLORS[site.technology] ?? DEFAULT_SOURCE_COLOR,
            },
        }));

        if (!map.getSource("sources-source")) {
            map.addSource("sources-source", {
                type: "geojson",
                data: { type: "FeatureCollection", features: [] },
            });
            map.addLayer({
                id: "sources-layer",
                type: "circle",
                source: "sources-source",
                paint: {
                    "circle-radius": 10,
                    "circle-color": ["get", "color"],
                    "circle-stroke-color": "#ffffff",
                    "circle-stroke-width": 2,
                    "circle-opacity": 0.9,
                },
            });
        }

        const source = map.getSource("sources-source") as maplibregl.GeoJSONSource | undefined;
        source?.setData({ type: "FeatureCollection", features });
    }, [heatSourceSites, mapReady]);

    // -----------------------------------------------------------------------
    // Callbacks
    // -----------------------------------------------------------------------

    const handleZoneClick = useCallback(
        (e: maplibregl.MapMouseEvent & { features?: maplibregl.MapGeoJSONFeature[] }) => {
            if (e.features && e.features.length > 0) {
                const feature = e.features[0];
                const props = feature?.properties as { id?: string; name?: string } | undefined;
                if (props?.id) {
                    // Dispatch a custom event for page-level handling.
                    window.dispatchEvent(
                        new CustomEvent("gis-zone-click", { detail: props }),
                    );
                }
            }
        },
        [],
    );

    useEffect(() => {
        const map = mapRef.current;
        if (!map || !mapReady) return;

        map.on("click", "zones-layer", handleZoneClick);
        map.on("click", "sources-layer", handleZoneClick);

        return () => {
            map.off("click", "zones-layer", handleZoneClick);
            map.off("click", "sources-layer", handleZoneClick);
        };
    }, [mapReady, handleZoneClick]);

    // -----------------------------------------------------------------------
    // Render
    // -----------------------------------------------------------------------

    return (
        <div
            ref={mapContainerRef}
            style={{
                width: "100%",
                height: "100%",
                minHeight: "400px",
                borderRadius: "8px",
                overflow: "hidden",
            }}
            aria-label="GIS network map"
            role="application"
        />
    );
}
