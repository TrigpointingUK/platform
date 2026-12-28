"""
CRUD operations for location search.

Supports both OSGB (British National Grid) and Irish Grid reference parsing.
"""

import re
from typing import List, Literal, Optional, Tuple

from sqlalchemy import func, or_
from sqlalchemy.engine import Row
from sqlalchemy.orm import Query, Session

from api.models.location import Postcode, Town
from api.models.trig import Trig
from api.services.coordinate_service import (
    convert_irish_to_wgs84,
    convert_osgb_to_wgs84,
    irish_gridref_to_eastings_northings,
    is_irish_gridref,
    is_osgb_gridref,
)
from api.utils.geodesy import osgb_to_wgs84 as geodesy_osgb_to_wgs84

# Grid system type for parsed results
GridSystem = Literal["gb", "ie"]

# OSGB Grid reference mapping for 100km squares
OSGB_GRID_LETTERS = {
    "SV": (0, 0),
    "SW": (1, 0),
    "SX": (2, 0),
    "SY": (3, 0),
    "SZ": (4, 0),
    "TV": (5, 0),
    "TW": (6, 0),
    "SR": (1, 1),
    "SS": (2, 1),
    "ST": (3, 1),
    "SU": (4, 1),
    "TQ": (5, 1),
    "TR": (6, 1),
    "SM": (1, 2),
    "SN": (2, 2),
    "SO": (3, 2),
    "SP": (4, 2),
    "TL": (5, 2),
    "TM": (6, 2),
    "SH": (2, 3),
    "SJ": (3, 3),
    "SK": (4, 3),
    "TF": (5, 3),
    "TG": (6, 3),
    "SC": (2, 4),
    "SD": (3, 4),
    "SE": (4, 4),
    "TA": (5, 4),
    "NW": (1, 5),
    "NX": (2, 5),
    "NY": (3, 5),
    "NZ": (4, 5),
    "OV": (5, 5),
    "NR": (1, 6),
    "NS": (2, 6),
    "NT": (3, 6),
    "NU": (4, 6),
    "NL": (1, 7),
    "NM": (2, 7),
    "NN": (3, 7),
    "NO": (4, 7),
    "NF": (1, 8),
    "NG": (2, 8),
    "NH": (3, 8),
    "NJ": (4, 8),
    "NK": (5, 8),
    "NA": (1, 9),
    "NB": (2, 9),
    "NC": (3, 9),
    "ND": (4, 9),
    "HW": (1, 10),
    "HX": (2, 10),
    "HY": (3, 10),
    "HZ": (4, 10),
    "HT": (3, 11),
    "HU": (4, 11),
    "HP": (4, 12),
}


def _name_or_waypoint_query(db: Session, query: str) -> Query:
    return (
        db.query(Trig)
        .filter(
            or_(
                Trig.name.ilike(f"%{query}%"),
                Trig.waypoint.ilike(f"{query.upper()}%"),
            )
        )
        .filter(Trig.status_id < 90)  # Exclude soft-deleted
    )


def search_trigpoints_by_name_or_waypoint(
    db: Session, query: str, limit: int = 10
) -> List[Trig]:
    """
    Search trigpoints by name or waypoint code.

    Excludes soft-deleted records (status >= 90).

    Args:
        db: Database session
        query: Search query
        limit: Maximum results to return

    Returns:
        List of Trig objects matching the query
    """
    return _name_or_waypoint_query(db, query).limit(limit).all()


def count_trigpoints_by_name_or_waypoint(db: Session, query: str) -> int:
    """Count trigpoints matching search_trigpoints_by_name_or_waypoint()."""
    return (
        _name_or_waypoint_query(db, query).with_entities(func.count(Trig.id)).scalar()
        or 0
    )


def search_trigpoints_by_station_number(
    db: Session, query: str, skip: int = 0, limit: int = 10
) -> List[Trig]:
    """
    Search trigpoints by station numbers (fb_number and variant station numbers).

    Excludes soft-deleted records (status >= 90).

    Note: stn_number field is deprecated - searches only the specific variants
    (active, passive, osgb36) to encourage migration to specific fields.

    Args:
        db: Database session
        query: Search query
        skip: Number of results to skip
        limit: Maximum results to return

    Returns:
        List of Trig objects matching the query
    """
    query_upper = query.upper()
    return (
        db.query(Trig)
        .filter(
            or_(
                Trig.fb_number.ilike(f"%{query_upper}%"),
                Trig.stn_number_active.ilike(f"%{query_upper}%"),
                Trig.stn_number_passive.ilike(f"%{query_upper}%"),
                Trig.stn_number_osgb36.ilike(f"%{query_upper}%"),
            )
        )
        .filter(Trig.status_id < 90)  # Exclude soft-deleted
        .offset(skip)
        .limit(limit)
        .all()
    )


def count_trigpoints_by_station_number(db: Session, query: str) -> int:
    """
    Count trigpoints matching station number query.

    Excludes soft-deleted records (status >= 90).

    Note: stn_number field is deprecated - counts only the specific variants
    (active, passive, osgb36) to encourage migration to specific fields.

    Args:
        db: Database session
        query: Search query

    Returns:
        Count of matching trigpoints
    """
    query_upper = query.upper()
    return (
        db.query(Trig)
        .filter(
            or_(
                Trig.fb_number.ilike(f"%{query_upper}%"),
                Trig.stn_number_active.ilike(f"%{query_upper}%"),
                Trig.stn_number_passive.ilike(f"%{query_upper}%"),
                Trig.stn_number_osgb36.ilike(f"%{query_upper}%"),
            )
        )
        .filter(Trig.status_id < 90)  # Exclude soft-deleted
        .count()
    )


def search_towns(db: Session, query: str, limit: int = 10) -> List[Town]:
    """
    Search towns by name.

    Args:
        db: Database session
        query: Search query
        limit: Maximum results to return

    Returns:
        List of Town objects matching the query
    """
    return db.query(Town).filter(Town.name.ilike(f"%{query}%")).limit(limit).all()


def count_towns(db: Session, query: str) -> int:
    """Count towns matching search_towns()."""
    return db.query(Town).filter(Town.name.ilike(f"%{query}%")).count()


def _postcode_query(db: Session, query: str) -> Optional[Query]:
    """Match literal NSPL prefixes using the same collation as the search index."""
    prefix = " ".join(query.upper().split())
    # General searches can contain whitespace or LIKE wildcards. Neither
    # should accidentally expand to a search of the entire postcode table.
    if not re.fullmatch(r"[A-Z0-9 ]{1,10}", prefix):
        return None

    code = Postcode.code.collate("C")
    return (
        db.query(Postcode.code, Postcode.lat, Postcode.long)
        .filter(code.like(f"{prefix}%"))
        .order_by(code)
    )


def search_postcodes(
    db: Session, query: str, skip: int = 0, limit: int = 10
) -> List[Row]:
    """Return postcode coordinates for the location suggestions list."""
    matches = _postcode_query(db, query)
    if matches is None:
        return []
    return matches.offset(skip).limit(limit).all()


def search_postcodes_with_total(
    db: Session, query: str, skip: int = 0, limit: int = 10
) -> Tuple[List[Row], int]:
    """Return a page and an exact total, counting only when necessary."""
    matches = _postcode_query(db, query)
    if matches is None:
        return [], 0

    # One extra row distinguishes a full final page from a page with more
    # results. An empty page after an offset may be past the end.
    rows = matches.offset(skip).limit(limit + 1).all()
    if len(rows) <= limit and (rows or skip == 0):
        return rows, skip + len(rows)

    total = matches.order_by(None).with_entities(func.count()).scalar()
    return rows[:limit], total


def osgb_to_wgs84(eastings: int, northings: int) -> Tuple[float, float]:
    """
    Convert OSGB36 eastings/northings to WGS84 lat/lon using Helmert transformation.

    Uses the proper implementation from api.utils.geodesy which includes:
    - Inverse Transverse Mercator projection (OSGB36 grid → OSGB36 lat/lon)
    - Full 7-parameter Helmert transformation (OSGB36 → WGS84)
    - Accuracy within metres across all of GB

    Args:
        eastings: OSGB eastings
        northings: OSGB northings

    Returns:
        Tuple of (latitude, longitude) in WGS84
    """
    return geodesy_osgb_to_wgs84(eastings, northings)


def parse_grid_reference(
    gridref: str,
) -> Optional[Tuple[float, float, str, GridSystem]]:
    """
    Parse an OSGB or Irish grid reference and return WGS84 coordinates.

    Automatically detects whether the input is an OSGB (2-letter) or Irish (1-letter)
    grid reference and uses the appropriate conversion.

    Supports formats like:
    - OSGB: "SK123456", "SK 123 456", "SK12345678"
    - Irish: "O123456", "O 123 456", "O12345678"

    Args:
        gridref: Grid reference string (OSGB or Irish)

    Returns:
        Tuple of (lat, lon, normalized_gridref, grid_system) or None if invalid
        grid_system is 'gb' for OSGB or 'ie' for Irish Grid
    """
    # Normalize: uppercase, remove spaces
    gridref_norm = gridref.upper().replace(" ", "")

    # Try Irish Grid first (single letter)
    if is_irish_gridref(gridref_norm):
        try:
            eastings, northings = irish_gridref_to_eastings_northings(gridref_norm)
            lon, lat, _ = convert_irish_to_wgs84(eastings, northings)

            # Format normalized gridref
            match = re.match(r"([A-HJ-Z])(\d+)", gridref_norm)
            if match:
                letter = match.group(1)
                digits = match.group(2)
                mid = len(digits) // 2
                e_str = digits[:mid].ljust(5, "0")
                n_str = digits[mid:].ljust(5, "0")
                normalized = f"{letter} {e_str} {n_str}"
                return lat, lon, normalized, "ie"
        except (ValueError, IndexError):
            pass

    # Try OSGB Grid (two letters)
    if is_osgb_gridref(gridref_norm):
        match = re.match(r"([A-Z]{2})(\d+)", gridref_norm)
        if match:
            letters, digits = match.groups()

            # Check if letters are valid
            if letters not in OSGB_GRID_LETTERS:
                return None

            # Digits must be even length (pairs for easting/northing)
            if len(digits) % 2 != 0:
                return None

            # Split digits into easting/northing
            mid = len(digits) // 2
            easting_str = digits[:mid]
            northing_str = digits[mid:]

            # Pad to 5 digits (1m resolution)
            easting_str = easting_str.ljust(5, "0")
            northing_str = northing_str.ljust(5, "0")

            # Get 100km square offset
            square_e, square_n = OSGB_GRID_LETTERS[letters]

            # Calculate full easting/northing
            eastings = square_e * 100000 + int(easting_str)
            northings = square_n * 100000 + int(northing_str)

            # Convert to WGS84 using OSTN15-backed service for accuracy
            try:
                out_lon, out_lat, _ = convert_osgb_to_wgs84(
                    float(eastings), float(northings)
                )
            except Exception:
                # Fall back to Helmert if OSTN15 fails (e.g. outside grid)
                out_lat, out_lon = osgb_to_wgs84(eastings, northings)

            # Format normalized gridref
            normalized = f"{letters} {easting_str} {northing_str}"

            return out_lat, out_lon, normalized, "gb"

    return None


def parse_grid_reference_legacy(gridref: str) -> Optional[Tuple[float, float, str]]:
    """
    Parse an OSGB grid reference and return WGS84 coordinates.

    Legacy function for backwards compatibility - use parse_grid_reference instead.

    Args:
        gridref: OSGB grid reference string

    Returns:
        Tuple of (lat, lon, normalized_gridref) or None if invalid
    """
    result = parse_grid_reference(gridref)
    if result is not None:
        lat, lon, normalized, _ = result
        return lat, lon, normalized
    return None


def parse_latlon_string(text: str) -> Optional[Tuple[float, float]]:
    """
    Parse various lat/lon string formats.

    Supports formats like:
    - "51.5, -0.12"
    - "51.5,-0.12"
    - "51.5 -0.12"
    - "51.5N 0.12W"
    - "51.5N, 0.12W"

    Args:
        text: String to parse

    Returns:
        Tuple of (lat, lon) or None if invalid
    """
    # Remove common formatting
    text = text.strip().upper()

    # Try comma-separated
    if "," in text:
        parts = text.split(",")
        if len(parts) == 2:
            try:
                lat = float(parts[0].strip().replace("N", "").replace("S", ""))
                lon = float(parts[1].strip().replace("E", "").replace("W", ""))

                # Handle N/S/E/W indicators
                if "S" in parts[0]:
                    lat = -lat
                if "W" in parts[1]:
                    lon = -lon

                # Validate reasonable UK + Ireland bounds
                # Extended west to -11 to cover western Ireland
                if 49 <= lat <= 61 and -11 <= lon <= 2:
                    return lat, lon
            except ValueError:
                pass

    # Try space-separated
    parts = text.split()
    if len(parts) == 2:
        try:
            lat_str = parts[0].replace("N", "").replace("S", "")
            lon_str = parts[1].replace("E", "").replace("W", "")

            lat = float(lat_str)
            lon = float(lon_str)

            if "S" in parts[0]:
                lat = -lat
            if "W" in parts[1]:
                lon = -lon

            # Validate reasonable UK + Ireland bounds
            # Extended west to -11 to cover western Ireland
            if 49 <= lat <= 61 and -11 <= lon <= 2:
                return lat, lon
        except ValueError:
            pass

    return None
