"""Responses Cloudflare may keep, and settings the web app has to share."""

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api.core.config import settings


@pytest.mark.parametrize(
    "path, edge_seconds",
    [("/news", 300), ("/conditions", 86400), ("/areas/types", 86400)],
)
def test_shared_responses_tell_cloudflare_how_long(
    client: TestClient, path: str, edge_seconds: int
):
    response = client.get(f"{settings.API_V1_STR}{path}")
    assert response.status_code == 200
    header = response.headers["cache-control"]
    assert header.startswith("public,")
    assert f"s-maxage={edge_seconds}" in header


def test_web_app_shrinks_photos_to_the_api_limit():
    source = Path(__file__).parents[2] / "web/src/lib/shrinkPhoto.ts"
    match = re.search(r"MAX_PHOTO_DIMENSION = (\d+);", source.read_text())
    assert match and int(match.group(1)) == settings.MAX_IMAGE_DIMENSION
