"""
Tests for services/chat/tools.py — SQL validation, result formatting, trig lookup.
"""

from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy import text

from api.services.chat.tools import (
    _format_results,
    _trig_to_dict,
    _validate_sql,
    lookup_trig,
    query_database,
)


class TestValidateSql:
    def test_valid_select(self):
        _validate_sql("SELECT id, name FROM trig LIMIT 10")

    def test_rejects_insert(self):
        with pytest.raises(ValueError, match="SELECT"):
            _validate_sql("INSERT INTO trig (name) VALUES ('test')")

    def test_rejects_update(self):
        with pytest.raises(ValueError, match="SELECT"):
            _validate_sql("UPDATE trig SET name = 'x'")

    def test_rejects_delete(self):
        with pytest.raises(ValueError, match="SELECT"):
            _validate_sql("DELETE FROM trig WHERE id = 1")

    def test_rejects_drop(self):
        with pytest.raises(ValueError, match="SELECT"):
            _validate_sql("DROP TABLE trig")

    def test_rejects_multiple_statements(self):
        with pytest.raises(ValueError, match="Multiple"):
            _validate_sql("SELECT 1; SELECT 2")

    def test_allows_trailing_semicolon(self):
        _validate_sql("SELECT id FROM trig;")

    def test_rejects_pii_columns(self):
        with pytest.raises(ValueError, match="personal data"):
            _validate_sql('SELECT email FROM "user"')

    def test_rejects_auth0_user_id(self):
        with pytest.raises(ValueError, match="personal data"):
            _validate_sql('SELECT auth0_user_id FROM "user"')

    def test_rejects_firstname(self):
        with pytest.raises(ValueError, match="personal data"):
            _validate_sql('SELECT firstname FROM "user"')

    def test_rejects_non_select(self):
        with pytest.raises(ValueError, match="SELECT"):
            _validate_sql("EXPLAIN SELECT 1")

    def test_rejects_truncate(self):
        with pytest.raises(ValueError, match="SELECT"):
            _validate_sql("TRUNCATE trig")


class TestFormatResults:
    def test_empty_results(self):
        result = _format_results(["id", "name"], [], "SELECT 1")
        assert "no results" in result

    def test_formats_rows(self):
        result = _format_results(
            ["id", "name"],
            [(1, "Test"), (2, "Other")],
            "SELECT id, name FROM trig",
        )
        assert "1" in result
        assert "Test" in result
        assert "Other" in result

    def test_notes_truncation(self):
        rows = [(i, f"Name {i}") for i in range(50)]
        result = _format_results(["id", "name"], rows, "SELECT 1", truncated=True)
        assert "more rows not shown (showing first 50)" in result

    def test_no_truncation_note_when_complete(self):
        result = _format_results(["id"], [(1,)], "SELECT 1")
        assert "more rows" not in result

    def test_handles_none_values(self):
        result = _format_results(["id", "val"], [(1, None)], "SELECT 1")
        assert "NULL" in result


class TestTrigToDict:
    def test_converts_trig_model(self):
        trig = MagicMock()
        trig.waypoint = "TP1234"
        trig.name = "Leith Hill"
        trig.fb_number = "S1234"
        trig.type_name = "Pillar"
        trig.category_name = "Primary"
        trig.condition = "G"
        trig.town = "Dorking"
        trig.wgs_lat = 51.1756
        trig.wgs_long = -0.3754
        trig.osgb_gridref = "TQ 13900 43200"
        trig.historic_use = "Primary"
        trig.current_use = "Passive station"

        result = _trig_to_dict(trig)
        assert result["waypoint"] == "TP1234"
        assert result["name"] == "Leith Hill"
        assert result["wgs_lat"] == 51.1756

    def test_handles_none_coordinates(self):
        trig = MagicMock()
        trig.waypoint = "TP0001"
        trig.name = "Unknown"
        trig.fb_number = None
        trig.type_name = None
        trig.category_name = None
        trig.condition = None
        trig.town = None
        trig.wgs_lat = None
        trig.wgs_long = None
        trig.osgb_gridref = None
        trig.historic_use = None
        trig.current_use = None

        result = _trig_to_dict(trig)
        assert result["wgs_lat"] is None
        assert result["wgs_long"] is None


class TestLookupTrig:
    def test_returns_empty_for_blank_query(self):
        db = MagicMock()
        assert lookup_trig("", db) == []
        assert lookup_trig("   ", db) == []

    @patch("api.services.chat.tools.trig_crud")
    def test_waypoint_exact_match(self, mock_crud):
        db = MagicMock()
        mock_trig = MagicMock()
        mock_trig.waypoint = "TP1234"
        mock_trig.name = "Test"
        mock_trig.fb_number = "FB1"
        mock_trig.type_name = "Pillar"
        mock_trig.category_name = "Primary"
        mock_trig.condition = "G"
        mock_trig.town = "Town"
        mock_trig.wgs_lat = 51.0
        mock_trig.wgs_long = -1.0
        mock_trig.osgb_gridref = "TQ 000 000"
        mock_trig.historic_use = "Primary"
        mock_trig.current_use = "Passive"

        mock_crud.get_trig_by_waypoint.return_value = mock_trig
        results = lookup_trig("TP1234", db)
        assert len(results) == 1
        assert results[0]["waypoint"] == "TP1234"

    @patch("api.services.chat.tools.trig_crud")
    @patch("api.services.chat.tools.locations_crud")
    def test_falls_back_to_name_search(self, mock_loc_crud, mock_trig_crud):
        db = MagicMock()
        mock_trig = MagicMock()
        mock_trig.waypoint = "TP5678"
        mock_trig.name = "Leith Hill"
        mock_trig.fb_number = "S5678"
        mock_trig.type_name = "Pillar"
        mock_trig.category_name = "Primary"
        mock_trig.condition = "G"
        mock_trig.town = "Dorking"
        mock_trig.wgs_lat = 51.17
        mock_trig.wgs_long = -0.37
        mock_trig.osgb_gridref = "TQ 139 432"
        mock_trig.historic_use = "Primary"
        mock_trig.current_use = "Passive"

        mock_loc_crud.search_trigpoints_by_name_or_waypoint.return_value = [mock_trig]
        results = lookup_trig("Leith Hill", db)
        assert len(results) == 1
        assert results[0]["name"] == "Leith Hill"


class TestQueryDatabaseReadOnly:
    """Generated SQL runs read-only with a timeout, against the real test DB."""

    def _run(self, db, sql):
        with patch("api.services.chat.tools._generate_sql", return_value=sql):
            return query_database("question", db)

    def test_plain_select_still_works(self, db):
        result = self._run(db, "SELECT 1 AS one")
        assert "one" in result
        assert "Query failed" not in result

    def test_writing_function_is_refused(self, db):
        db.execute(text("CREATE SEQUENCE chat_read_only_test_seq"))
        result = self._run(db, "SELECT nextval('chat_read_only_test_seq')")
        assert "Query failed" in result
        assert "read-only transaction" in result

    def test_long_query_times_out(self, db, monkeypatch):
        monkeypatch.setattr("api.services.chat.tools.SQL_STATEMENT_TIMEOUT_MS", 100)
        result = self._run(db, "SELECT pg_sleep(2)")
        assert "Query failed" in result
        assert "statement timeout" in result

    def test_rows_are_bounded(self, db):
        result = self._run(db, "SELECT g AS n FROM generate_series(1, 100000) g")
        assert "Query failed" not in result
        assert "more rows not shown (showing first 50)" in result
        assert "\n50\n" in result
        assert "\n51\n" not in result

    def test_rows_past_the_cap_are_never_produced(self, db):
        # Only the last row divides by zero. A client-side cursor would build
        # every row and fail; the server-side cursor stops after the cap.
        result = self._run(
            db, "SELECT 1 / (g - 100000) AS n FROM generate_series(1, 100000) g"
        )
        assert "Query failed" not in result
        assert "more rows not shown" in result

    def test_failed_fetch_is_reported(self, db):
        # Division by zero is raised while rows are fetched from the cursor.
        result = self._run(db, "SELECT 1 / (g - 3) FROM generate_series(1, 100) g")
        assert "Query failed" in result
        assert "division by zero" in result
        assert db.execute(text("SELECT 1")).scalar() == 1

    def test_settings_do_not_leak_into_session(self, db):
        timeout_before = db.execute(text("SHOW statement_timeout")).scalar()
        self._run(db, "SELECT 1")
        read_only = db.execute(text("SHOW transaction_read_only")).scalar()
        timeout_after = db.execute(text("SHOW statement_timeout")).scalar()
        assert read_only == "off"
        assert timeout_after == timeout_before
