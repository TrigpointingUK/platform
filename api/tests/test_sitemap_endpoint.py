"""
Tests for the sitemap endpoints.
"""

from datetime import date, datetime, time
from unittest.mock import patch

from api.api.v1.endpoints.sitemap import _api_base_url, _format_date, _site_base_url
from api.models import TLog, TPhoto


class TestHelperFunctions:
    def test_format_date_with_none(self):
        assert _format_date(None) is None

    def test_format_date_with_date(self):
        assert _format_date(date(2024, 6, 15)) == "2024-06-15"

    def test_format_date_with_datetime(self):
        assert _format_date(datetime(2024, 6, 15, 10, 30)) == "2024-06-15"

    @patch("api.api.v1.endpoints.sitemap.settings")
    def test_site_base_url_production(self, mock_settings):
        mock_settings.ENVIRONMENT = "production"
        assert _site_base_url() == "https://trigpointing.uk"

    @patch("api.api.v1.endpoints.sitemap.settings")
    def test_site_base_url_staging(self, mock_settings):
        mock_settings.ENVIRONMENT = "staging"
        assert _site_base_url() == "https://trigpointing.me"

    @patch("api.api.v1.endpoints.sitemap.settings")
    def test_api_base_url_production(self, mock_settings):
        mock_settings.ENVIRONMENT = "production"
        assert _api_base_url() == "https://api.trigpointing.uk"

    @patch("api.api.v1.endpoints.sitemap.settings")
    def test_api_base_url_staging(self, mock_settings):
        mock_settings.ENVIRONMENT = "staging"
        assert _api_base_url() == "https://api.trigpointing.me"


class TestSitemapIndex:
    def test_returns_xml(self, client, db, make_trig):
        make_trig()
        resp = client.get("/v1/sitemap")
        assert resp.status_code == 200
        assert "application/xml" in resp.headers["content-type"]
        assert "<sitemapindex" in resp.text
        assert "/v1/sitemap/static" in resp.text
        assert "/v1/sitemap/trigs" in resp.text
        assert "/v1/sitemap/photos" in resp.text


class TestSitemapStatic:
    def test_returns_xml_with_static_pages(self, client):
        resp = client.get("/v1/sitemap/static")
        assert resp.status_code == 200
        assert "<urlset" in resp.text
        assert "/trigs" in resp.text
        assert "/news" in resp.text
        assert "/about" in resp.text
        assert "/contact" in resp.text


class TestSitemapTrigs:
    def test_returns_xml_with_trigs(self, client, db, make_trig):
        trig = make_trig()
        resp = client.get("/v1/sitemap/trigs?page=1")
        assert resp.status_code == 200
        assert "<urlset" in resp.text
        assert f"/trigs/{trig.id}" in resp.text

    def test_pagination(self, client, db, make_trig):
        make_trig()
        resp = client.get("/v1/sitemap/trigs?page=99999")
        assert resp.status_code == 200
        assert "<urlset" in resp.text


class TestSitemapPhotos:
    def test_returns_xml(self, client, db):
        resp = client.get("/v1/sitemap/photos")
        assert resp.status_code == 200
        assert "<urlset" in resp.text

    def test_lists_trigs_with_visible_photos_whatever_their_licence(
        self, client, db, test_user, make_trig
    ):
        def trig_with_photo(*, licence="Y", deleted="N", log_status="P"):
            trig = make_trig()
            log = TLog(
                trig_id=trig.id,
                user_id=test_user.id,
                date=date(2024, 6, 1),
                time=time(12, 0),
                osgb_eastings=0,
                osgb_northings=0,
                osgb_gridref="",
                fb_number="",
                condition="G",
                comment="",
                score=5,
                ip_addr="127.0.0.1",
                source="W",
                status=log_status,
            )
            db.add(log)
            db.flush()
            db.add(
                TPhoto(
                    tlog_id=log.id,
                    server_id=1,
                    type="T",
                    filename="a.jpg",
                    filesize=1,
                    height=1,
                    width=1,
                    icon_filename="i.jpg",
                    icon_filesize=1,
                    icon_height=1,
                    icon_width=1,
                    name="Photo",
                    text_desc="",
                    ip_addr="127.0.0.1",
                    public_ind=licence,
                    deleted_ind=deleted,
                    source="W",
                )
            )
            db.commit()
            return trig.id

        # public_ind is the photo's licence, not whether it can be seen
        listed = [trig_with_photo(licence="Y"), trig_with_photo(licence="N")]
        unlisted = [
            trig_with_photo(deleted="Y"),
            trig_with_photo(log_status="D"),
            make_trig().id,
        ]

        xml = client.get("/v1/sitemap/photos").text

        for trig_id in listed:
            assert xml.count(f"/trigs/{trig_id}/photos</loc>") == 1
        for trig_id in unlisted:
            assert f"/trigs/{trig_id}/photos</loc>" not in xml
