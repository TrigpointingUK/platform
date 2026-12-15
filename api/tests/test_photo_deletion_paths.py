"""
Every way a photo can be deleted must hide its S3 objects and clear its caches.

Covers audit findings #8 (photo and log delete left objects public), #26 (photo
cache outlived log delete), #27 (OG cards) and #50 (orphaned-log delete left photos
live with no log).
"""

from datetime import date, datetime
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from api.models.tphoto import TPhoto
from api.models.trig import Trig
from api.models.user import TLog, User


def _log(db: Session, user: User, trig_id, status: str = "P") -> TLog:
    log = TLog(
        trig_id=trig_id,
        user_id=user.id,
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


def _photo(db: Session, log: TLog) -> TPhoto:
    photo = TPhoto(
        tlog_id=log.id,
        user_id=log.user_id,
        server_id=1,
        type="T",
        filename="000/P00001.jpg",
        filesize=1,
        height=1,
        width=1,
        icon_filename="000/I00001.jpg",
        icon_filesize=1,
        icon_height=1,
        icon_width=1,
        name="n",
        text_desc="",
        ip_addr="127.0.0.1",
        public_ind="Y",
        deleted_ind="N",
        source="W",
        crt_timestamp=datetime.now(),
    )
    db.add(photo)
    db.commit()
    db.refresh(photo)
    return photo


@patch("api.api.v1.endpoints.photos.forget_opengraph_cards")
@patch("api.api.v1.endpoints.photos.hide_deleted_photos")
def test_member_photo_delete_hides_objects_and_drops_cards(
    mock_hide, mock_og, client: TestClient, db: Session, make_user, test_trig
):
    user = make_user()
    log = _log(db, user, test_trig.id)
    photo = _photo(db, log)

    r = client.delete(
        f"/v1/photos/{photo.id}",
        headers={"Authorization": f"Bearer auth0_user_{user.id}"},
    )

    assert r.status_code == 204
    db.refresh(photo)
    assert photo.deleted_ind == "Y"
    assert photo.deleted_at is not None
    assert mock_hide.call_args.args[1] == [photo.id]
    assert mock_hide.call_args.kwargs["reason"] == "photo_deleted"
    assert mock_og.call_args.kwargs == {"log_ids": [log.id], "trig_ids": [test_trig.id]}


@patch("api.crud.tlog.invalidate_patterns")
@patch("api.api.v1.endpoints.logs.forget_opengraph_cards")
@patch("api.api.v1.endpoints.logs.hide_deleted_photos")
def test_member_log_delete_hides_photos_and_clears_each_photo_cache(
    mock_hide,
    mock_og,
    mock_patterns,
    client: TestClient,
    db: Session,
    make_user,
    test_trig,
):
    user = make_user()
    log = _log(db, user, test_trig.id)
    p1, p2 = _photo(db, log), _photo(db, log)
    log_id = int(log.id)

    r = client.delete(
        f"/v1/logs/{log_id}", headers={"Authorization": f"Bearer auth0_user_{user.id}"}
    )

    assert r.status_code == 204
    for p in (p1, p2):
        db.refresh(p)
        assert p.deleted_ind == "Y"
        assert p.tlog_id is None
        assert p.user_id == user.id  # owner kept after the log is gone (#4)
    assert sorted(mock_hide.call_args.args[1]) == sorted([p1.id, p2.id])
    assert mock_hide.call_args.kwargs["reason"] == "log_deleted"
    cleared = [pat for call in mock_patterns.call_args_list for pat in call.args[0]]
    assert f"photo:{p1.id}:*" in cleared and f"photo:{p2.id}:*" in cleared  # #26
    assert mock_og.call_args.kwargs["log_ids"] == [log_id]


@patch("api.services.photo_storage.forget_opengraph_cards")
@patch("api.services.photo_storage.hide_deleted_photos")
def test_admin_orphaned_log_delete_soft_deletes_and_hides_photos(
    mock_hide, _mock_og, client: TestClient, db: Session, make_user, make_trig
):
    user = make_user()
    trig = make_trig()
    log = _log(db, user, trig.id)
    photo = _photo(db, log)
    # Deleting the trig orphans the log (the foreign key sets trig_id NULL).
    db.query(Trig).filter(Trig.id == trig.id).delete()
    db.commit()

    r = client.delete(
        f"/v1/admin/logs/{log.id}/orphaned",
        headers={"Authorization": "Bearer auth0_admin"},
    )

    assert r.status_code == 200, r.text
    db.refresh(photo)
    # Previously the photo stayed live ('N') with tlog_id NULL and public (#50).
    assert photo.deleted_ind == "Y"
    assert photo.tlog_id is None
    assert mock_hide.call_args.args[1] == [photo.id]
    assert mock_hide.call_args.kwargs["reason"] == "orphaned_log_deleted"
