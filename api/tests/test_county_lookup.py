"""Tests for stored trig memberships, spatial county lookups and exports."""

from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy import event

from api.crud import area as area_crud
from api.crud import trig as trig_crud
from api.models.area import TRIG_AREA, Area, AreaType
from api.services import export_formats


@pytest.fixture
def add_membership(db):
    """The test schema has no spatial triggers, so seed memberships explicitly."""

    def add(trig, type_id, code, name):
        area_type = db.get(AreaType, type_id)
        if area_type is None:
            area_type = AreaType(
                id=type_id, code=f"type_{type_id}", name=f"Area {type_id}"
            )
            db.add(area_type)
        area = Area(
            area_type=area_type, code=code, name=name, boundary="MULTIPOLYGON EMPTY"
        )
        db.add(area)
        db.flush()
        db.execute(
            TRIG_AREA.insert().values(
                trig_id=trig.id,
                area_id=area.id,
                area_type_id=type_id,
                area_type_code=area_type.code,
            )
        )

    return add


def test_county_lookups_and_filter(db, test_trig, test_trig_two, add_membership):
    add_membership(test_trig, 3, "E92000001", "England")
    add_membership(test_trig, 7, "HRT", "Hertfordshire")
    add_membership(test_trig_two, 3, "IE", "Ireland")
    with patch("sqlalchemy.inspect") as inspect:
        assert area_crud.get_county_name_for_trig(db, test_trig.id) == "Hertfordshire"
        assert area_crud.get_county_name_for_trig(db, test_trig_two.id) is None
        assert export_formats.get_county_names_for_trigs(
            db, [test_trig.id, test_trig_two.id]
        ) == {test_trig.id: "Hertfordshire"}
        assert trig_crud.list_trigs_filtered(db, county="Hertfordshire") == [test_trig]
        assert trig_crud.list_trigs_filtered(db, county="England") == []
        inspect.assert_not_called()


def test_empty_trig_ids_returns_empty_dict():
    db = MagicMock()
    assert area_crud.get_county_names_for_trigs(db, []) == {}
    db.query.assert_not_called()


@pytest.mark.parametrize(
    "code, country, grid, county",
    [
        ("E92000001", "England", "gb", "Surrey"),
        ("N92000002", "Northern Ireland", "ie", "Antrim"),
        ("IE", "Ireland", "ie", None),
        ("unknown", "Other", None, None),
        (None, None, None, None),
    ],
)
def test_trig_detail_area_queries(
    db, client, test_trig, add_membership, code, country, grid, county
):
    if country:
        add_membership(test_trig, 3, code, country)
    if county:
        add_membership(test_trig, 7, "county", county)
    add_membership(test_trig, 8, "other", "Unrelated area")

    statements = []

    @event.listens_for(db.connection(), "before_cursor_execute")
    def capture_sql(conn, cursor, statement, params, context, executemany):
        statements.append(statement.lower())

    for path in (
        f"{test_trig.id}?include=details,stats,attrs",
        f"waypoint/{test_trig.waypoint}",
    ):
        statements.clear()
        response = client.get(f"/v1/trigs/{path}")
        assert response.status_code == 200
        data = response.json()
        assert data["country_name"] == country
        assert data["grid_system"] == grid
        if path.startswith("waypoint/"):
            assert data["details"] is None
        else:
            assert data["details"]["county"] == county
        assert sum("trig_area" in sql for sql in statements) == 1
        assert not any("st_covers" in sql or "pg_catalog" in sql for sql in statements)


def test_shared_boundary_uses_lowest_area_id(db, test_trig, add_membership):
    add_membership(test_trig, 3, "W92000004", "Wales")
    add_membership(test_trig, 3, "E92000001", "England")
    assert area_crud.get_country_and_county_for_trig(db, test_trig.id) == (
        "W92000004",
        "Wales",
        None,
    )


class TestGetCountyNamesForPoints:
    """Tests for the get_county_names_for_points batch spatial lookup."""

    @pytest.fixture
    def counties(self, db):
        """Two square counties, and a country that covers both."""
        for type_id, name, west, east in (
            (7, "Westshire", -2, -1),
            (7, "Eastshire", -1, 0),
            (3, "Bigland", -2, 0),
        ):
            if db.get(AreaType, type_id) is None:
                db.add(AreaType(id=type_id, code=f"type_{type_id}", name=name))
                db.flush()
            ring = f"{west} 51,{east} 51,{east} 52,{west} 52,{west} 51"
            db.add(
                Area(
                    area_type_id=type_id,
                    name=name,
                    boundary=f"SRID=4326;MULTIPOLYGON((({ring})))",
                )
            )
        db.flush()

    def test_names_follow_input_order(self, db, counties, count_queries):
        points = [(51.5, -0.5), (10.0, 10.0), (51.5, -1.5), (51.6, -0.4)]
        with count_queries() as statements:
            names = area_crud.get_county_names_for_points(db, points)
        assert names == ["Eastshire", None, "Westshire", "Eastshire"]
        assert len(statements) == 1
        # Any other cast can't use ix_area_boundary_geom_gist
        assert "CAST(area.boundary AS geometry)" in statements[0]

    def test_no_points_runs_no_query(self, db, count_queries):
        with count_queries() as statements:
            assert area_crud.get_county_names_for_points(db, []) == []
        assert statements == []

    def test_sqlite_returns_none(self):
        mock_db = MagicMock()
        mock_db.bind.dialect.name = "sqlite"
        assert area_crud.get_county_names_for_points(mock_db, [(51.5, -0.1)]) == [None]
        mock_db.execute.assert_not_called()

    def test_with_exception_returns_none(self):
        """Test that database exceptions return None gracefully."""
        mock_db = MagicMock()
        mock_db.bind.dialect.name = "postgresql"
        mock_db.execute.side_effect = Exception("PostGIS error")
        assert area_crud.get_county_names_for_points(
            mock_db, [(51.5, -0.1), (51.6, -0.2)]
        ) == [None, None]


class TestSearchLocationHelpers:
    """Tests for search result helper functions in the locations endpoint."""

    def _make_mock_trig(
        self,
        id: int = 1,
        waypoint: str = "TP0001",
        name: str = "Test Trig",
        town: str = "ST ALBANS",
        wgs_lat: float = 51.75,
        wgs_long: float = -0.34,
        type_name: str = "Pillar",
        category_code: str = "PILLAR",
        fb_number: str = "",
        stn_number_active: str = "",
        stn_number_passive: str = "",
        stn_number_osgb36: str = "",
    ) -> MagicMock:
        """Create a mock Trig for search helper tests."""
        mock_trig = MagicMock()
        mock_trig.id = id
        mock_trig.waypoint = waypoint
        mock_trig.name = name
        mock_trig.town = town
        mock_trig.wgs_lat = wgs_lat
        mock_trig.wgs_long = wgs_long
        mock_trig.fb_number = fb_number
        mock_trig.stn_number_active = stn_number_active
        mock_trig.stn_number_passive = stn_number_passive
        mock_trig.stn_number_osgb36 = stn_number_osgb36

        mock_category = MagicMock()
        mock_category.code = category_code
        mock_type = MagicMock()
        mock_type.name = type_name
        mock_type.category = mock_category
        mock_trig.trig_type = mock_type

        return mock_trig

    def test_trig_description_with_waypoint_and_type(self):
        """Test description contains waypoint and type name."""
        from api.api.v1.endpoints.locations import _trig_description

        trig = self._make_mock_trig(waypoint="TP1234", type_name="Pillar")
        result = _trig_description(trig)
        assert result == "TP1234 - Pillar"

    def test_trig_description_no_type(self):
        """Test description with waypoint only (no type)."""
        from api.api.v1.endpoints.locations import _trig_description

        trig = self._make_mock_trig(waypoint="TP1234")
        trig.trig_type = None
        result = _trig_description(trig)
        assert result == "TP1234"

    def test_trig_description_fallback(self):
        """Test description falls back to 'Trigpoint' when no data."""
        from api.api.v1.endpoints.locations import _trig_description

        trig = self._make_mock_trig(waypoint="")
        trig.trig_type = None
        result = _trig_description(trig)
        assert result == "Trigpoint"

    def test_trig_location_title_cases_town(self):
        """Test town name is title-cased (e.g. ST ALBANS -> St Albans)."""
        from api.api.v1.endpoints.locations import _trig_location

        trig = self._make_mock_trig(town="ST ALBANS")
        result = _trig_location(trig, county_name="Hertfordshire")
        assert result == "St Albans, Hertfordshire"

    def test_trig_location_town_only(self):
        """Test location with town but no county."""
        from api.api.v1.endpoints.locations import _trig_location

        trig = self._make_mock_trig(town="WESTMINSTER")
        result = _trig_location(trig, county_name=None)
        assert result == "Westminster"

    def test_trig_location_county_only(self):
        """Test location with county but empty town."""
        from api.api.v1.endpoints.locations import _trig_location

        trig = self._make_mock_trig(town="")
        result = _trig_location(trig, county_name="Greater London")
        assert result == "Greater London"

    def test_trig_location_none_when_empty(self):
        """Test location returns None when no town or county."""
        from api.api.v1.endpoints.locations import _trig_location

        trig = self._make_mock_trig(town="")
        result = _trig_location(trig, county_name=None)
        assert result is None

    def test_trig_category_code(self):
        """Test category code extraction."""
        from api.api.v1.endpoints.locations import _trig_category_code

        trig = self._make_mock_trig(category_code="FBM")
        result = _trig_category_code(trig)
        assert result == "FBM"

    def test_trig_category_code_none_when_no_type(self):
        """Test category code returns None when no type."""
        from api.api.v1.endpoints.locations import _trig_category_code

        trig = self._make_mock_trig()
        trig.trig_type = None
        result = _trig_category_code(trig)
        assert result is None

    def test_station_number_description_fb_match(self):
        """Test station number description shows matched FB number."""
        from api.api.v1.endpoints.locations import _station_number_description

        trig = self._make_mock_trig(waypoint="TP0001", fb_number="S1234")
        result = _station_number_description(trig, "S1234")
        assert "TP0001" in result
        assert "FB: S1234" in result

    def test_station_number_description_fallback(self):
        """Test station number description fallback."""
        from api.api.v1.endpoints.locations import _station_number_description

        trig = self._make_mock_trig(waypoint="")
        result = _station_number_description(trig, "NOMATCH")
        assert result == "Station Number"

    def test_trigs_to_search_results_populates_fields(self):
        """Test _trigs_to_search_results populates location and category_code."""
        from api.api.v1.endpoints.locations import _trigs_to_search_results

        trig = self._make_mock_trig(id=42, town="EDALE", category_code="PILLAR")
        mock_db = MagicMock()
        mock_db.bind.dialect.name = "sqlite"

        items = _trigs_to_search_results([trig], mock_db)
        assert len(items) == 1
        item = items[0]
        assert item.type == "trigpoint"
        assert item.description == "TP0001 - Pillar"
        assert item.location == "Edale"
        assert item.category_code == "PILLAR"
        assert item.id == "42"

    def test_trigs_to_search_results_skips_invalid(self):
        """Test that trigs with missing fields are skipped."""
        from api.api.v1.endpoints.locations import _trigs_to_search_results

        trig = self._make_mock_trig()
        trig.name = None
        mock_db = MagicMock()
        mock_db.bind.dialect.name = "sqlite"

        items = _trigs_to_search_results([trig], mock_db)
        assert len(items) == 0

    def test_station_trigs_to_search_results_populates_fields(self):
        """Test _station_trigs_to_search_results populates all new fields."""
        from api.api.v1.endpoints.locations import _station_trigs_to_search_results

        trig = self._make_mock_trig(
            id=99, fb_number="S5678", town="GLOSSOP", category_code="FBM"
        )
        mock_db = MagicMock()
        mock_db.bind.dialect.name = "sqlite"

        items = _station_trigs_to_search_results([trig], "S5678", mock_db)
        assert len(items) == 1
        item = items[0]
        assert item.type == "station_number"
        assert "FB: S5678" in item.description
        assert item.location == "Glossop"
        assert item.category_code == "FBM"

    def test_towns_to_search_results_title_cases_name(self):
        """Test town results have title-cased names and UK Town description."""
        from api.api.v1.endpoints.locations import _towns_to_search_results

        mock_town = MagicMock()
        mock_town.name = "ST ALBANS"
        mock_town.wgs_lat = 51.75
        mock_town.wgs_long = -0.34

        mock_db = MagicMock()
        mock_db.bind.dialect.name = "sqlite"

        items = _towns_to_search_results([mock_town], mock_db)
        assert len(items) == 1
        assert items[0].name == "St Albans"
        assert items[0].description == "UK Town"
        assert items[0].type == "town"

    def test_towns_to_search_results_with_county(self):
        """Test town results include county when spatial lookup succeeds."""
        from api.api.v1.endpoints.locations import _towns_to_search_results

        mock_town = MagicMock()
        mock_town.name = "WATFORD"
        mock_town.wgs_lat = 51.65
        mock_town.wgs_long = -0.39

        mock_db = MagicMock()
        mock_db.bind.dialect.name = "postgresql"

        with patch.object(
            area_crud, "get_county_names_for_points", return_value=["Hertfordshire"]
        ):
            items = _towns_to_search_results([mock_town], mock_db)

        assert len(items) == 1
        assert items[0].description == "UK Town - Hertfordshire"

    def test_towns_to_search_results_skips_invalid(self):
        """Test that towns with missing fields are skipped."""
        from api.api.v1.endpoints.locations import _towns_to_search_results

        mock_town = MagicMock()
        mock_town.name = None
        mock_town.wgs_lat = 51.0
        mock_town.wgs_long = -1.0

        mock_db = MagicMock()
        mock_db.bind.dialect.name = "sqlite"

        items = _towns_to_search_results([mock_town], mock_db)
        assert len(items) == 0


class TestExportWithCountyNames:
    """Tests for export functions with county_names parameter."""

    def _make_mock_trig(
        self,
        id: int = 1,
        waypoint: str = "TP0001",
        name: str = "Test Trig",
        condition: str = "G",
        status_id: int = 1,
        wgs_lat: float = 51.5074,
        wgs_long: float = -0.1278,
        wgs_height: int = 100,
        osgb_gridref: str = "TQ 30000 80000",
        fb_number: str = "S1234",
        type_code: str = "PILLAR",
        type_name: str = "Pillar",
        category_code: str = "PILLAR",
        category_name: str = "Pillar",
    ) -> MagicMock:
        """Create a mock Trig object for testing."""
        mock_trig = MagicMock()
        mock_trig.id = id
        mock_trig.waypoint = waypoint
        mock_trig.name = name
        mock_trig.condition = condition
        mock_trig.status_id = status_id
        mock_trig.wgs_lat = wgs_lat
        mock_trig.wgs_long = wgs_long
        mock_trig.wgs_height = wgs_height
        mock_trig.osgb_gridref = osgb_gridref
        mock_trig.fb_number = fb_number

        mock_category = MagicMock()
        mock_category.code = category_code
        mock_category.name = category_name
        mock_type = MagicMock()
        mock_type.code = type_code
        mock_type.name = type_name
        mock_type.category = mock_category
        mock_trig.trig_type = mock_type

        return mock_trig

    def test_csv_export_with_county_names(self):
        """Test CSV export includes county names when provided."""
        trig = self._make_mock_trig(id=1)
        county_names = {1: "Greater London"}

        result = export_formats.trigs_to_csv([trig], county_names=county_names)

        assert "Greater London" in result
        assert "county" in result.lower()

    def test_csv_export_without_county_names(self):
        """Test CSV export works without county_names (uses empty string)."""
        trig = self._make_mock_trig(id=1)

        result = export_formats.trigs_to_csv([trig], county_names={})

        # Should still have county column but empty
        assert "county" in result.lower()

    def test_geojson_export_with_county_names(self):
        """Test GeoJSON export includes county names when provided."""
        trig = self._make_mock_trig(id=1)
        county_names = {1: "Greater London"}

        result = export_formats.trigs_to_geojson([trig], county_names=county_names)

        assert result["features"][0]["properties"]["county"] == "Greater London"

    def test_geojson_export_without_county_names(self):
        """Test GeoJSON export works without county_names."""
        trig = self._make_mock_trig(id=1)

        result = export_formats.trigs_to_geojson([trig], county_names={})

        # Should still have county property but empty string
        assert result["features"][0]["properties"]["county"] == ""

    def test_kml_export_with_county_names(self):
        """Test KML export includes county names when provided."""
        trig = self._make_mock_trig(id=1)
        county_names = {1: "Greater London"}

        result = export_formats.trigs_to_kml([trig], county_names=county_names)

        assert "Greater London" in result

    def test_kml_export_without_county_names(self):
        """Test KML export works without county_names."""
        trig = self._make_mock_trig(id=1)

        # Should not raise an error
        result = export_formats.trigs_to_kml([trig], county_names={})
        assert result is not None
        assert "<?xml" in result
