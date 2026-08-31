"""OSM PBF reader — extracts buildings, roads, and land-use from a city PBF.

Single-pass osmium.SimpleHandler: collects all node coordinates in the node
stream, then resolves way node-refs into shapely geometries in the way stream.

Returns three GeoDataFrames (EPSG:4326) with computed columns for downstream
composer pipeline stages.

Usage::

    >>> from composer.osm_reader import read_city
    >>> buildings, roads, landuse = read_city("data/processed/osm/xian.osm.pbf")
"""

import warnings

import geopandas as gpd
import osmium
from pyproj import Geod
from shapely.geometry import LineString, MultiPolygon, Polygon
from shapely.validation import make_valid

# ---------------------------------------------------------------------------
# Geodesic calculator (WGS84 ellipsoid)
# ---------------------------------------------------------------------------

_GEOD = Geod(ellps="WGS84")


def _geodesic_area_m2(geometry: Polygon | MultiPolygon) -> float:
    """Compute geodesic area [m^2] for a shapely polygon/multipolygon."""
    try:
        area, _ = _GEOD.geometry_area_perimeter(geometry)
        return abs(area)
    except Exception:
        return 0.0


def _geodesic_length_m(geometry: LineString) -> float:
    """Compute geodesic length [m] for a shapely LineString."""
    try:
        return _GEOD.geometry_length(geometry)
    except Exception:
        return 0.0


# ---------------------------------------------------------------------------
# OSM handler
# ---------------------------------------------------------------------------


class _CityHandler(osmium.SimpleHandler):
    """Collect node coords; extract building / highway / landuse ways.

    NODE STREAM
        Populates ``_nodes: dict[int, (lon, lat)]`` — all valid nodes.

    WAY STREAM
        For each way carrying a ``building``, ``highway``, or ``landuse`` tag,
        resolves node refs to coordinates and builds a shapely geometry.

        - **building**  → Polygon   (closed, >=3 unique nodes)
        - **highway**   → LineString (>=2 points)
        - **landuse**   → Polygon   (closed, >=3 unique nodes)

        Invalid polygons are passed through ``shapely.make_valid()``; ways
        whose geometry cannot be repaired are silently skipped.

        Ways referencing a node not found in ``_nodes`` are skipped entirely.

    Attributes
    ----------
    buildings : list[dict]
        Each dict has ``"osm_id"``, ``"geometry"`` (Polygon/MultiPolygon),
        and all raw OSM tags as string-keyed columns.
    roads : list[dict]
        Same shape; geometry is LineString.
    landuse : list[dict]
        Same shape; geometry is Polygon/MultiPolygon.
    """

    def __init__(self) -> None:
        super().__init__()
        self._nodes: dict[int, tuple[float, float]] = {}
        self.buildings: list[dict[str, object]] = []
        self.roads: list[dict[str, object]] = []
        self.landuse: list[dict[str, object]] = []

    # -- node stream -------------------------------------------------------

    def node(self, n: osmium.osm.Node) -> None:
        if n.location.valid():
            self._nodes[n.id] = (n.location.lon, n.location.lat)

    # -- way stream --------------------------------------------------------

    def way(self, w: osmium.osm.Way) -> None:
        tags: dict[str, str] = {}
        for t in w.tags:
            tags[t.k] = t.v

        is_building = "building" in tags
        is_highway = "highway" in tags
        is_landuse = "landuse" in tags

        if not (is_building or is_highway or is_landuse):
            return

        # Resolve node references → coordinate list.
        coords: list[tuple[float, float]] = []
        for ref in w.nodes:
            loc = self._nodes.get(ref.ref)
            if loc is None:
                return  # missing node → skip entire way
            coords.append(loc)

        # Dispatch by type.
        if is_building:
            geom = _coords_to_polygon(coords)
            if geom is None:
                return
            record: dict[str, object] = {"osm_id": w.id, "geometry": geom}
            record.update(tags)
            self.buildings.append(record)

        elif is_highway:
            if len(coords) < 2:
                return
            try:
                geom = LineString(coords)
            except Exception:
                return
            if geom.is_empty:
                return
            record = {"osm_id": w.id, "geometry": geom}
            record.update(tags)
            self.roads.append(record)

        elif is_landuse:
            geom = _coords_to_polygon(coords)
            if geom is None:
                return
            record = {"osm_id": w.id, "geometry": geom}
            record.update(tags)
            self.landuse.append(record)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _coords_to_polygon(
    coords: list[tuple[float, float]],
) -> Polygon | MultiPolygon | None:
    """Build a closed Polygon from a coordinate ring.

    Returns None if the ring has fewer than 3 unique points or the geometry
    cannot be repaired by ``make_valid()``.
    """
    # Deduplicate consecutive identical points.
    unique: list[tuple[float, float]] = []
    for c in coords:
        if not unique or c != unique[-1]:
            unique.append(c)
    if len(unique) < 3:
        return None

    # Ensure the ring is closed.
    if unique[0] != unique[-1]:
        unique.append(unique[0])

    try:
        geom: Polygon | MultiPolygon = Polygon(unique)
    except Exception:
        return None

    if not geom.is_valid:
        try:
            geom = make_valid(geom)
        except Exception:
            return None
        if geom.is_empty or not isinstance(geom, (Polygon, MultiPolygon)):
            return None

    return geom


def _ensure_columns(
    gdf: gpd.GeoDataFrame,
    required: list[str],
) -> gpd.GeoDataFrame:
    """Add missing columns (filled with None) so the GDF has the required set."""
    for col in required:
        if col not in gdf.columns:
            gdf[col] = None
    return gdf


# ---------------------------------------------------------------------------
# GDF builders
# ---------------------------------------------------------------------------


def _build_buildings_gdf(records: list[dict[str, object]]) -> gpd.GeoDataFrame:
    """Assemble the buildings GeoDataFrame with computed columns."""
    if not records:
        return _empty_buildings_gdf()

    gdf = gpd.GeoDataFrame(records, crs="EPSG:4326", geometry="geometry")

    # Computed columns.  centroid in EPSG:4326 is intentional — we want lon/lat.
    with warnings.catch_warnings():
        warnings.filterwarnings(
            "ignore",
            message="Geometry is in a geographic CRS",
            category=UserWarning,
        )
        centroids = gdf.geometry.centroid
    gdf["centroid_lon"] = centroids.x
    gdf["centroid_lat"] = centroids.y
    gdf["footprint_area_m2"] = gdf.geometry.apply(_geodesic_area_m2)

    # Ensure required tag columns exist.
    gdf = _ensure_columns(gdf, ["building", "amenity", "building_levels", "height"])

    # Stable column order: id, key tags, computed, geometry last.
    ordered = [
        "osm_id",
        "building",
        "amenity",
        "building_levels",
        "height",
        "centroid_lon",
        "centroid_lat",
        "footprint_area_m2",
    ]
    extra = [c for c in gdf.columns if c not in ordered and c != "geometry"]
    return gdf[ordered + extra + ["geometry"]]


def _build_roads_gdf(records: list[dict[str, object]]) -> gpd.GeoDataFrame:
    """Assemble the roads GeoDataFrame with computed columns."""
    if not records:
        return _empty_roads_gdf()

    gdf = gpd.GeoDataFrame(records, crs="EPSG:4326", geometry="geometry")
    gdf["length_m"] = gdf.geometry.apply(_geodesic_length_m)
    gdf = _ensure_columns(gdf, ["highway"])

    ordered = ["osm_id", "highway", "length_m"]
    extra = [c for c in gdf.columns if c not in ordered and c != "geometry"]
    return gdf[ordered + extra + ["geometry"]]


def _build_landuse_gdf(records: list[dict[str, object]]) -> gpd.GeoDataFrame:
    """Assemble the landuse GeoDataFrame with computed columns."""
    if not records:
        return _empty_landuse_gdf()

    gdf = gpd.GeoDataFrame(records, crs="EPSG:4326", geometry="geometry")
    gdf["area_m2"] = gdf.geometry.apply(_geodesic_area_m2)
    gdf = _ensure_columns(gdf, ["landuse"])

    ordered = ["osm_id", "landuse", "area_m2"]
    extra = [c for c in gdf.columns if c not in ordered and c != "geometry"]
    return gdf[ordered + extra + ["geometry"]]


# ---------------------------------------------------------------------------
# Empty-GDF factories (for edge cases)
# ---------------------------------------------------------------------------


def _empty_buildings_gdf() -> gpd.GeoDataFrame:
    return gpd.GeoDataFrame(
        columns=[
            "osm_id", "building", "amenity", "building_levels", "height",
            "centroid_lon", "centroid_lat", "footprint_area_m2", "geometry",
        ],
        crs="EPSG:4326",
    )


def _empty_roads_gdf() -> gpd.GeoDataFrame:
    return gpd.GeoDataFrame(
        columns=["osm_id", "highway", "length_m", "geometry"],
        crs="EPSG:4326",
    )


def _empty_landuse_gdf() -> gpd.GeoDataFrame:
    return gpd.GeoDataFrame(
        columns=["osm_id", "landuse", "area_m2", "geometry"],
        crs="EPSG:4326",
    )


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def read_city(
    pbf_path: str,
) -> tuple[gpd.GeoDataFrame, gpd.GeoDataFrame, gpd.GeoDataFrame]:
    """Read a city .osm.pbf file and return three GeoDataFrames.

    Parameters
    ----------
    pbf_path : str
        Path to a city-level ``.osm.pbf`` file (e.g. ``data/processed/osm/xian.osm.pbf``).

    Returns
    -------
    buildings : GeoDataFrame (Polygon / MultiPolygon)
        All ways with a ``building=*`` tag.
        Columns: ``osm_id``, ``building``, ``amenity``,
        ``building_levels``, ``height``, ``geometry``,
        ``centroid_lon``, ``centroid_lat``, ``footprint_area_m2``,
        plus all raw OSM tags present in the data.

    roads : GeoDataFrame (LineString)
        All ways with a ``highway=*`` tag.
        Columns: ``osm_id``, ``highway``, ``geometry``, ``length_m``,
        plus all raw OSM tags present in the data.

    landuse : GeoDataFrame (Polygon / MultiPolygon)
        All ways/relations with a ``landuse=*`` tag.
        Columns: ``osm_id``, ``landuse``, ``geometry``, ``area_m2``,
        plus all raw OSM tags present in the data.

    Notes
    -----
    - All GeoDataFrames use EPSG:4326 (WGS 84 lon/lat).
    - Areas and lengths are geodesic (WGS84 ellipsoid), computed via pyproj.
    - Invalid polygons are repaired with ``shapely.make_valid()``; ways that
      cannot be repaired are skipped.
    - Ways referencing a node not found in the node stream are skipped.
    - An empty or missing PBF returns three empty GeoDataFrames (never None).
    """
    handler = _CityHandler()
    handler.apply_file(pbf_path, locations=False)

    buildings = _build_buildings_gdf(handler.buildings)
    roads = _build_roads_gdf(handler.roads)
    landuse = _build_landuse_gdf(handler.landuse)

    return buildings, roads, landuse
