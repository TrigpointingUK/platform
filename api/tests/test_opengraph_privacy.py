"""
OpenGraph cards must only show what is public, and must go when what they show goes.

Covers security audit run-3: #4 and #10 (cards and HTML for draft logs), #8 (draft
photos in trig and log cards), #9 (paid OS tiles fetched outside the tile limits),
#39 and #57 (deletions leave other cards showing the photo), #45 (a card drawn
during a deletion is uploaded after it), #54 (housekeeping leaves cards) and #24
(photo sitemap lists draft-only trigs).

The photo selection tests run against the real database with trig, tlog and tphoto
all populated, since mocked queries have hidden broken joins before.
"""

from datetime import date, datetime
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy.orm import Session

from api.models.user import TLog
from api.services import opengraph_service
from api.services.opengraph_service import (
    OpenGraphService,
    _fetch_single_tile,
    _select_photos_for_log,
    _select_photos_for_trig,
)
from api.services.photo_storage import forget_opengraph_cards
from api.tests.photo_helpers import make_photo

CLIENT_IP = "203.0.113.7"


def _log(db: Session, user_id: int, trig_id: int, status: str = "P") -> TLog:
    log = TLog(
        trig_id=trig_id,
        user_id=user_id,
        comment="c",
        condition="G",
        date=date.today(),
        time=datetime.now().time(),
        osgb_eastings=1,
        osgb_northings=1,
        osgb_gridref="AA 00000 00000",
        fb_number="",
        score=0,
        ip_addr="127.0.0.1",
        source="W",
        status=status,
    )
    db.add(log)
    db.commit()
    db.refresh(log)
    return log


def _live_photo(db: Session, photo_id: int, log: TLog, type_: str = "T"):
    return make_photo(
        db,
        photo_id,
        tlog_id=log.id,
        user_id=log.user_id,
        deleted_ind="N",
        type=type_,
    )


# --- #8: draft photos never reach a card ---------------------------------------


def test_trig_card_photos_skip_draft_logs(db: Session, make_user, test_trig):
    member, drafter = make_user(), make_user()
    published = _log(db, member.id, test_trig.id)
    draft = _log(db, drafter.id, test_trig.id, status="D")
    shown = _live_photo(db, 930001, published)
    _live_photo(db, 930002, draft, type_="F")

    ids = [p.id for p in _select_photos_for_trig(db, test_trig.id, limit=4)]

    assert ids == [shown.id]


def test_log_card_skips_the_members_drafts_and_other_drafts(
    db: Session, make_user, test_trig
):
    member, drafter = make_user(), make_user()
    log = _log(db, member.id, test_trig.id)
    own_draft = _log(db, member.id, test_trig.id, status="D")
    other_draft = _log(db, drafter.id, test_trig.id, status="D")
    other_published = _log(db, drafter.id, test_trig.id)
    own = _live_photo(db, 930011, log)
    _live_photo(db, 930012, own_draft, type_="F")
    _live_photo(db, 930013, other_draft, type_="L")
    supplement = _live_photo(db, 930014, other_published, type_="O")

    ids = {p.id for p in _select_photos_for_log(db, log, test_trig.id, limit=4)}

    assert ids == {own.id, supplement.id}


# --- #4, #10: draft logs have no card and no OG page ---------------------------


@patch("api.api.v1.endpoints.opengraph.OpenGraphService")
@pytest.mark.parametrize("path", ["opengraph", "opengraph-image"])
def test_draft_log_og_routes_are_not_found(
    MockService, path, client, db: Session, make_user, test_trig
):
    draft = _log(db, make_user().id, test_trig.id, status="D")

    r = client.get(f"/v1/logs/{draft.id}/{path}", follow_redirects=False)

    assert r.status_code == 404
    MockService.return_value.get_or_create_log_image.assert_not_called()


def test_service_refuses_to_draw_a_draft_log(db: Session, make_user, test_trig):
    draft = _log(db, make_user().id, test_trig.id, status="D")
    svc = OpenGraphService()
    svc.check_image_fresh = MagicMock(return_value=False)  # type: ignore[method-assign]
    svc.upload_image = MagicMock()  # type: ignore[method-assign]

    with pytest.raises(ValueError, match="not found"):
        svc.get_or_create_log_image(int(draft.id), db, client_ip=CLIENT_IP)
    svc.upload_image.assert_not_called()


@patch("api.api.v1.endpoints.opengraph.OpenGraphService")
def test_og_routes_pass_the_client_ip(MockService, client, db, make_user, test_trig):
    svc = MockService.return_value
    svc.get_or_create_trig_image.return_value = "https://example.test/t.png"
    svc.get_or_create_log_image.return_value = "https://example.test/l.png"
    log = _log(db, make_user().id, test_trig.id)
    headers = {"CF-Connecting-IP": "2001:db8:1:2::7"}

    client.get(
        f"/v1/trigs/{test_trig.id}/opengraph-image",
        headers=headers,
        follow_redirects=False,
    )
    client.get(f"/v1/logs/{log.id}/opengraph-image", headers=headers)

    for call in (svc.get_or_create_trig_image, svc.get_or_create_log_image):
        assert call.call_args.kwargs["client_ip"] == "2001:db8:1:2::7"


# --- #45: re-check what the card shows before uploading it ----------------------


def test_card_is_not_uploaded_when_its_photo_was_deleted_meanwhile(
    db: Session, make_user, test_trig
):
    log = _log(db, make_user().id, test_trig.id)
    photo = _live_photo(db, 930021, log)
    svc = OpenGraphService()
    svc.check_image_fresh = MagicMock(return_value=False)  # type: ignore[method-assign]
    svc.upload_image = MagicMock()  # type: ignore[method-assign]

    def draw_then_delete(*args, **kwargs):
        photo.deleted_ind = "Y"  # the owner deletes it while the card is drawn
        db.commit()
        return opengraph_service.CardImage(b"png", [photo.id])

    with patch.object(svc, "_generate_trig_image", side_effect=draw_then_delete):
        with pytest.raises(RuntimeError):
            svc.get_or_create_trig_image(test_trig.id, db, client_ip=CLIENT_IP)
    svc.upload_image.assert_not_called()


def test_card_is_not_uploaded_when_its_log_was_deleted_meanwhile(
    db: Session, make_user, test_trig
):
    log = _log(db, make_user().id, test_trig.id)
    log_id = int(log.id)
    svc = OpenGraphService()
    svc.check_image_fresh = MagicMock(return_value=False)  # type: ignore[method-assign]
    svc.upload_image = MagicMock()  # type: ignore[method-assign]

    def draw_then_delete(*args, **kwargs):
        db.query(TLog).filter(TLog.id == log_id).delete()
        db.commit()
        return opengraph_service.CardImage(b"png", [])

    with patch.object(svc, "_generate_log_image", side_effect=draw_then_delete):
        with pytest.raises(RuntimeError):
            svc.get_or_create_log_image(log_id, db, client_ip=CLIENT_IP)
    svc.upload_image.assert_not_called()


def test_unchanged_card_is_uploaded(db: Session, make_user, test_trig):
    log = _log(db, make_user().id, test_trig.id)
    photo = _live_photo(db, 930031, log)
    svc = OpenGraphService()
    svc.check_image_fresh = MagicMock(return_value=False)  # type: ignore[method-assign]
    svc.upload_image = MagicMock(return_value="https://x/logs/1.png")  # type: ignore[method-assign]

    with patch.object(
        svc,
        "_generate_log_image",
        return_value=opengraph_service.CardImage(b"png", [photo.id]),
    ):
        url = svc.get_or_create_log_image(int(log.id), db, client_ip=CLIENT_IP)

    assert url == "https://x/logs/1.png"
    svc.upload_image.assert_called_once_with("logs", log.id, b"png")


# --- #9: paid tiles go through the tile limits ------------------------------------


def _tracker(allowed: bool) -> MagicMock:
    tracker = MagicMock()
    tracker.consume.return_value = (
        (True, None) if allowed else (False, "IP address premium tile limit exceeded")
    )
    return tracker


@patch("urllib.request.urlopen")
def test_tile_over_the_limit_is_not_fetched(mock_urlopen, tmp_path):
    tracker = _tracker(allowed=False)
    with patch.object(
        opengraph_service, "get_tile_usage_tracker", return_value=tracker
    ):
        img = _fetch_single_tile(
            "Leisure_27700", 8, 1, 2, tmp_path, client_ip="2001:db8:1:2::7"
        )

    assert img is None
    mock_urlopen.assert_not_called()
    tracker.consume.assert_called_once_with(
        "Leisure_27700", 8, False, "2001:db8:1:2::7", source="OpenGraph card"
    )


@patch("urllib.request.urlopen")
def test_fetched_tile_is_counted(mock_urlopen, tmp_path):
    import io

    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (256, 256)).save(buf, format="PNG")
    mock_urlopen.return_value.__enter__.return_value.read.return_value = buf.getvalue()
    tracker = _tracker(allowed=True)
    with (
        patch.object(opengraph_service, "get_tile_usage_tracker", return_value=tracker),
        patch.object(opengraph_service.settings, "OS_API_KEY", "og-test-key"),
    ):
        img = _fetch_single_tile(
            "Leisure_27700", 8, 1, 2, tmp_path, client_ip=CLIENT_IP
        )

    assert img is not None
    tracker.consume.assert_called_once_with(
        "Leisure_27700", 8, False, CLIENT_IP, source="OpenGraph card"
    )
    # The OS key travels in the `key` header, never in the URL.
    req = mock_urlopen.call_args.args[0]
    assert "key=" not in req.full_url
    assert req.get_header("Key") == "og-test-key"
    assert "og-test-key" not in req.full_url


def test_cached_tile_skips_the_limits(tmp_path):
    from PIL import Image

    cached = tmp_path / "Leisure_27700" / "8" / "1" / "2.png"
    cached.parent.mkdir(parents=True)
    Image.new("RGB", (256, 256)).save(cached)
    tracker = _tracker(allowed=False)
    with patch.object(
        opengraph_service, "get_tile_usage_tracker", return_value=tracker
    ):
        img = _fetch_single_tile(
            "Leisure_27700", 8, 1, 2, tmp_path, client_ip=CLIENT_IP
        )

    assert img is not None
    tracker.consume.assert_not_called()


@patch("urllib.request.urlopen", side_effect=OSError("upstream down"))
def test_failed_fetch_is_still_counted(mock_urlopen, tmp_path):
    tracker = _tracker(allowed=True)
    with (
        patch.object(opengraph_service, "get_tile_usage_tracker", return_value=tracker),
        patch.object(opengraph_service.settings, "OS_API_KEY", "og-test-key"),
    ):
        img = _fetch_single_tile(
            "Leisure_27700", 8, 1, 2, tmp_path, client_ip=CLIENT_IP
        )

    assert img is None
    mock_urlopen.assert_called_once()
    tracker.consume.assert_called_once()


# --- #39, #57, #54: deleting a photo forgets every card that may show it -----------


def _forgotten(mock_service) -> set[tuple[str, int]]:
    return {
        (t, int(i))
        for call in mock_service.return_value.delete_images.call_args_list
        for t, i in call.args[0]
    }


@patch("api.services.opengraph_service.OpenGraphService")
def test_forgetting_a_trig_forgets_every_log_card_on_it(
    MockService, db: Session, make_user, test_trig, test_trig_two
):
    a = _log(db, make_user().id, test_trig.id)
    b = _log(db, make_user().id, test_trig.id)
    elsewhere = _log(db, make_user().id, test_trig_two.id)

    forget_opengraph_cards(db, log_ids=[999999], trig_ids=[test_trig.id, None])

    forgotten = _forgotten(MockService)
    assert ("trigs", test_trig.id) in forgotten
    assert {("logs", a.id), ("logs", b.id), ("logs", 999999)} <= forgotten
    assert ("logs", elsewhere.id) not in forgotten
    assert ("trigs", test_trig_two.id) not in forgotten


def test_delete_images_batches_keys():
    svc = OpenGraphService()
    svc.s3_client = MagicMock()
    svc.s3_client.delete_objects.return_value = {}

    svc.delete_images([("logs", i) for i in range(2500)])

    sizes = [
        len(c.kwargs["Delete"]["Objects"])
        for c in svc.s3_client.delete_objects.call_args_list
    ]
    assert sizes == [1000, 1000, 500]


@patch("api.commands.photo_housekeeping.forget_opengraph_cards")
def test_housekeeping_forgets_the_cards_of_photos_it_hides(
    mock_forget, db: Session, make_user, test_trig
):
    from api.commands.photo_housekeeping import _forget_cards_showing

    log = _log(db, make_user().id, test_trig.id)
    on_log = make_photo(db, 930041, tlog_id=log.id, deleted_ind="Y")
    orphan = make_photo(db, 930042, deleted_ind="Y")

    _forget_cards_showing(db, [int(on_log.id), int(orphan.id)])

    assert mock_forget.call_args.kwargs == {
        "log_ids": [log.id],
        "trig_ids": [test_trig.id],
    }


# --- #24: the photo sitemap does not reveal draft-only trigs -----------------------


def test_photo_sitemap_skips_trigs_whose_photos_are_all_on_drafts(
    client, db: Session, make_user, test_trig, test_trig_two
):
    _live_photo(db, 930051, _log(db, make_user().id, test_trig.id, status="D"))
    _live_photo(db, 930052, _log(db, make_user().id, test_trig_two.id))

    text = client.get("/v1/sitemap/photos", headers={"Cache-Control": "no-cache"}).text

    assert f"/trigs/{test_trig_two.id}/photos" in text
    assert f"/trigs/{test_trig.id}/photos" not in text
