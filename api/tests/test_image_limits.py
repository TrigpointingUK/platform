"""
Tests for pre-decode image limits (pixel count, JPEG scan and marker count)
and their use in photo and avatar uploads.
"""

import io
import time
from unittest.mock import patch

from PIL import Image

from api.core.config import settings
from api.services.avatar_service import AvatarService
from api.services.image_processor import ImageProcessor
from api.utils.image_limits import (
    MAX_JPEG_EXIF_SEGMENTS,
    MAX_JPEG_MARKERS,
    MAX_JPEG_SCANS,
    check_decode_limits,
    check_raw_limits,
    jpeg_exceeds_scan_limit,
)


def _jpeg(width: int = 300, height: int = 200, **save_kwargs) -> bytes:
    # Noise-free gradient so the entropy data contains some 0xFF bytes.
    img = Image.linear_gradient("L").resize((width, height)).convert("RGB")
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=95, **save_kwargs)
    return buf.getvalue()


def _many_scan_jpeg(extra_scans: int = MAX_JPEG_SCANS + 50) -> bytes:
    """A real progressive JPEG with its last scan repeated many times.

    A raw FF DA can't occur inside entropy-coded data (0xFF is stuffed), so
    rfind locates the final SOS marker.
    """
    data = _jpeg(progressive=True)
    assert data.endswith(b"\xff\xd9")
    last_scan = data[data.rfind(b"\xff\xda") : -2]
    return data[:-2] + last_scan * extra_scans + b"\xff\xd9"


def _exif_flood_jpeg(segments: int = MAX_JPEG_MARKERS + 1) -> bytes:
    """SOI followed by many tiny 'Exif' APP1 segments and no frame or scan.

    Pillow's header parser joins every Exif APP1 payload with ``+=``, so the
    cost of Image.open grows with the square of the segment count.
    """
    app1 = b"\xff\xe1\x00\x10" + b"Exif\x00\x00" + b"\x00" * 8
    return b"\xff\xd8" + app1 * segments


def _with_app1_segments(payload_prefix: bytes, count: int) -> bytes:
    """A real JPEG with ``count`` extra APP1 segments inserted after SOI."""
    payload = payload_prefix + b"\x00" * 32
    app1 = b"\xff\xe1" + (len(payload) + 2).to_bytes(2, "big") + payload
    data = _jpeg()
    return data[:2] + app1 * count + data[2:]


def _no_open():
    """Fail the test if Image.open is reached."""
    return patch.object(Image, "open", side_effect=AssertionError("opened"))


def _bomb_jpeg(width: int = 10_000, height: int = 7_000) -> bytes:
    """A real JPEG header declaring width x height, with no scan data.

    Image.open accepts it from the header alone; only decoding would fail or
    allocate. 70M pixels is above both the photo and avatar limits.
    """
    header = _jpeg(16, 16)
    sof = header.find(b"\xff\xc0")
    assert sof > 0
    # SOF0: FF C0, length(2), precision(1), height(2), width(2), ...
    patched = bytearray(header)
    patched[sof + 5 : sof + 7] = height.to_bytes(2, "big")
    patched[sof + 7 : sof + 9] = width.to_bytes(2, "big")
    return bytes(patched)


class TestJpegScanLimit:
    def test_baseline_within_limit(self):
        assert jpeg_exceeds_scan_limit(_jpeg()) is False
        assert jpeg_exceeds_scan_limit(_jpeg(), max_scans=1) is False
        assert jpeg_exceeds_scan_limit(_jpeg(), max_scans=0) is True

    def test_progressive_within_limit(self):
        data = _jpeg(progressive=True)
        assert jpeg_exceeds_scan_limit(data) is False
        # Several scans, so a limit of one trips.
        assert jpeg_exceeds_scan_limit(data, max_scans=1) is True

    def test_repeated_scans_exceed_limit(self):
        assert jpeg_exceeds_scan_limit(_many_scan_jpeg()) is True

    def test_non_jpeg_is_not_flagged(self):
        assert jpeg_exceeds_scan_limit(b"\x89PNG\r\n\x1a\n" + b"\x00" * 100) is False
        assert jpeg_exceeds_scan_limit(b"") is False

    def test_stops_at_first_eoi(self):
        """MPO files hold several JPEGs; only the first is decoded."""
        assert jpeg_exceeds_scan_limit(_jpeg() + _many_scan_jpeg()) is False

    def test_ignores_stuffing_and_restart_markers(self):
        data = (
            b"\xff\xd8"
            + b"\xff\xda\x00\x02"  # SOS with empty header payload
            + b"\x12\xff\x00\x34\xff\xd0\x56\xff\xd7\x78"  # FF00, RST0, RST7
            + b"\xff\xff\x00"  # fill byte before stuffing
            + b"\xff\xd9"
        )
        assert jpeg_exceeds_scan_limit(data, max_scans=1) is False
        assert jpeg_exceeds_scan_limit(data, max_scans=0) is True

    def test_skips_marker_bytes_inside_segment_payloads(self):
        """FF DA inside an APPn payload (e.g. an EXIF thumbnail) isn't a scan."""
        payload = b"\xff\xda" * 20
        app1 = b"\xff\xe1" + (len(payload) + 2).to_bytes(2, "big") + payload
        data = b"\xff\xd8" + app1 + b"\xff\xda\x00\x02\x00" + b"\xff\xd9"
        assert jpeg_exceeds_scan_limit(data, max_scans=1) is False

    def test_many_tiny_segments_exceed_marker_cap(self):
        comments = b"\xff\xfe\x00\x02" * (MAX_JPEG_MARKERS + 1)
        assert jpeg_exceeds_scan_limit(b"\xff\xd8" + comments + b"\xff\xd9") is True

    def test_exif_segment_cap(self):
        at_cap = _with_app1_segments(b"Exif\x00\x00", MAX_JPEG_EXIF_SEGMENTS)
        assert jpeg_exceeds_scan_limit(at_cap) is False
        over = _with_app1_segments(b"Exif\x00\x00", MAX_JPEG_EXIF_SEGMENTS + 1)
        assert jpeg_exceeds_scan_limit(over) is True

    def test_non_exif_app1_segments_do_not_count_as_exif(self):
        """XMP also lives in APP1, but Pillow doesn't concatenate it."""
        xmp = _with_app1_segments(
            b"http://ns.adobe.com/xap/1.0/\x00", MAX_JPEG_EXIF_SEGMENTS + 10
        )
        assert jpeg_exceeds_scan_limit(xmp) is False

    def test_camera_exif_passes(self):
        img = Image.new("RGB", (200, 100), color="green")
        exif = img.getexif()
        exif[0x010F] = "Camera maker"
        exif[0x0112] = 6
        buf = io.BytesIO()
        img.save(buf, format="JPEG", exif=exif)
        assert jpeg_exceeds_scan_limit(buf.getvalue()) is False

    def test_crafted_entropy_data_is_fast(self):
        """Stuffing, restart markers and fill-byte runs are skipped in linear
        time: one regex search, no Python loop, and no regex backtracking."""
        sos = b"\xff\xd8\xff\xda\x00\x02"
        for body in (
            b"\xff\x00" * 5_000_000,
            b"\xff\xd0" * 5_000_000,
            b"\xff" * 10_000_000,
        ):
            start = time.perf_counter()
            assert jpeg_exceeds_scan_limit(sos + body) is False
            assert time.perf_counter() - start < 1.0

    def test_fill_bytes_before_marker(self):
        data = b"\xff\xd8" + b"\xff" * 1000 + b"\xda\x00\x02" + b"\xff\xd9"
        assert jpeg_exceeds_scan_limit(data, max_scans=0) is True

    def test_truncated_input_does_not_raise(self):
        data = _jpeg(progressive=True)
        for cut in range(0, len(data), max(1, len(data) // 50)):
            jpeg_exceeds_scan_limit(data[:cut])


class TestCheckRawLimits:
    def test_normal_jpeg_passes(self):
        assert check_raw_limits(_jpeg()) is None
        assert check_raw_limits(_jpeg(progressive=True)) is None

    def test_non_jpeg_passes(self):
        buf = io.BytesIO()
        Image.new("RGB", (60, 60)).save(buf, format="PNG")
        assert check_raw_limits(buf.getvalue()) is None

    def test_too_many_scans(self):
        reason = check_raw_limits(_many_scan_jpeg())
        assert reason and "scans" in reason

    def test_exif_segment_flood(self):
        reason = check_raw_limits(_exif_flood_jpeg())
        assert reason and "markers" in reason

    def test_few_large_exif_segments_rejected(self):
        """Under the marker cap, large Exif segments still cost Pillow about
        N * F / 2 bytes of copying, so their number is capped separately."""
        payload = b"Exif\x00\x00" + b"\x00" * 60_000
        app1 = b"\xff\xe1" + (len(payload) + 2).to_bytes(2, "big") + payload
        data = b"\xff\xd8" + app1 * (MAX_JPEG_EXIF_SEGMENTS + 1)
        reason = check_raw_limits(data)
        assert reason and "Exif segments" in reason

    def test_large_exif_segment_flood_is_fast(self):
        """A 20 MB flood would take Image.open hours; the cap stops early."""
        data = _exif_flood_jpeg(segments=1_100_000)
        start = time.perf_counter()
        assert check_raw_limits(data) is not None
        assert time.perf_counter() - start < 1.0


class TestCheckDecodeLimits:
    def test_normal_jpeg_passes(self):
        data = _jpeg()
        with Image.open(io.BytesIO(data)) as img:
            assert check_decode_limits(img, 1_000_000) is None

    def test_pixel_limit_inclusive(self):
        data = _jpeg(300, 200)
        with Image.open(io.BytesIO(data)) as img:
            assert check_decode_limits(img, 60_000) is None
        with Image.open(io.BytesIO(data)) as img:
            reason = check_decode_limits(img, 59_999)
        assert reason and "megapixels" in reason

    def test_global_pillow_backstop_lowered(self):
        assert Image.MAX_IMAGE_PIXELS == max(
            settings.MAX_IMAGE_PIXELS, settings.AVATAR_MAX_PIXELS
        )


class TestPhotoUploadLimits:
    def test_validate_rejects_pixel_bomb_without_decoding(self):
        bomb = _bomb_jpeg()
        with patch.object(Image.Image, "load", side_effect=AssertionError("decoded")):
            ok, msg = ImageProcessor().validate_image(bomb)
        assert ok is False
        assert "megapixels" in msg

    def test_validate_rejects_many_scans_without_decoding(self):
        data = _many_scan_jpeg()
        with patch.object(Image.Image, "load", side_effect=AssertionError("decoded")):
            ok, msg = ImageProcessor().validate_image(data)
        assert ok is False
        assert "scans" in msg

    def test_validate_rejects_exif_flood_before_open(self):
        with _no_open():
            ok, msg = ImageProcessor().validate_image(_exif_flood_jpeg())
        assert ok is False
        assert "markers" in msg

    def test_process_rejects_exif_flood_before_open(self):
        with _no_open():
            result = ImageProcessor().process_image(_exif_flood_jpeg())
        assert result == (None, None, None, None)

    def test_validate_accepts_progressive_jpeg(self):
        ok, _ = ImageProcessor().validate_image(_jpeg(progressive=True))
        assert ok is True

    def test_process_rejects_pixel_bomb(self):
        bomb = _bomb_jpeg()
        with patch.object(Image.Image, "load", side_effect=AssertionError("decoded")):
            assert ImageProcessor().process_image(bomb) == (None, None, None, None)

    def test_process_rejects_many_scans(self):
        data = _many_scan_jpeg()
        with patch.object(Image.Image, "load", side_effect=AssertionError("decoded")):
            assert ImageProcessor().process_image(data) == (None, None, None, None)

    def test_process_draft_decoding_keeps_output_size(self):
        """Reduced-scale JPEG decoding must not shrink below the target size."""
        with patch.object(settings, "MAX_IMAGE_DIMENSION", 500):
            _, _, dims, _ = ImageProcessor().process_image(_jpeg(2000, 1500))
        assert dims == (500, 375)

    def test_process_draft_decoding_with_exif_rotation(self):
        img = Image.new("RGB", (2000, 1500), color="blue")
        exif = img.getexif()
        exif[0x0112] = 6  # Rotate 90 CW
        buf = io.BytesIO()
        img.save(buf, format="JPEG", exif=exif)
        with patch.object(settings, "MAX_IMAGE_DIMENSION", 500):
            _, _, dims, _ = ImageProcessor().process_image(buf.getvalue())
        assert dims == (375, 500)


class TestAvatarUploadLimits:
    def test_validate_rejects_many_scans_without_decoding(self):
        data = _many_scan_jpeg()
        with patch.object(Image.Image, "load", side_effect=AssertionError("decoded")):
            ok, msg = AvatarService().validate_image(data)
        assert ok is False
        assert "scans" in msg

    def test_process_rejects_many_scans(self):
        data = _many_scan_jpeg()
        with patch.object(Image.Image, "load", side_effect=AssertionError("decoded")):
            assert AvatarService().process_image(data) is None

    def test_validate_rejects_exif_flood_before_open(self):
        with _no_open():
            ok, msg = AvatarService().validate_image(_exif_flood_jpeg())
        assert ok is False
        assert "markers" in msg

    def test_process_rejects_exif_flood_before_open(self):
        with _no_open():
            assert AvatarService().process_image(_exif_flood_jpeg()) is None

    def test_validate_accepts_png(self):
        buf = io.BytesIO()
        Image.new("RGB", (60, 60), color="red").save(buf, format="PNG")
        ok, _ = AvatarService().validate_image(buf.getvalue())
        assert ok is True
