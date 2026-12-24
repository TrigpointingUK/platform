"""
Pre-decode limits for user-uploaded images.

Pillow's Image.open only parses the header, so these checks run before any
pixel data is decoded. They bound two kinds of decode cost that the upload
byte-size limits don't:

- Memory: a small, highly compressed file can declare a huge canvas
  (a "decompression bomb"). We reject on width * height from the header.
- CPU: a progressive JPEG can contain an arbitrary number of scans, and the
  decoder walks every block of a component for each one. A few MB of cheap
  scans can hold a worker for minutes, even under the pixel limit. We count
  SOS markers before decoding.
- CPU in the header parse itself: Image.open walks every JPEG marker before
  the first scan, so the marker count must be capped on the raw bytes, before
  Image.open is called. Pillow also joins every Exif APP1 payload by copying
  the whole buffer so far, so the number of those segments is capped too.
"""

import re
from typing import Optional

from PIL import Image

from api.core.config import settings

# Encoders produce around 10 scans for a progressive colour JPEG (libjpeg's
# default script) and rarely more than a few dozen; baseline JPEGs have one.
MAX_JPEG_SCANS = 100

# Real JPEGs have a few dozen markers (a few hundred with large chunked
# ICC/XMP metadata). Capping the walk keeps it O(markers), not O(file size),
# for crafted files packed with tiny segments.
MAX_JPEG_MARKERS = 2000

# Standard EXIF fits in one APP1 segment (64 KB); a few cameras spill maker
# notes into a second or third. Pillow concatenates each further Exif APP1
# payload with ``+=``, copying everything gathered so far, so N segments in a
# file of F bytes cost about N * F / 2 bytes of copying with the GIL held:
# about 1 s for 2000 segments in 20 MB. Capping N keeps that negligible.
MAX_JPEG_EXIF_SEGMENTS = 16

# Process-wide backstop for any decode that skips the explicit checks: Pillow
# warns above MAX_IMAGE_PIXELS and raises DecompressionBombError above twice
# that. Our explicit per-upload limits are at or below this value.
Image.MAX_IMAGE_PIXELS = max(settings.MAX_IMAGE_PIXELS, settings.AVATAR_MAX_PIXELS)

# The next real marker: 0xFF followed by a code that isn't byte stuffing (00),
# TEM (01), RSTn (D0-D7), a stray SOI (D8) or another 0xFF, none of which
# carry a length or matter here. Searching with a regex skips entropy-coded
# data in C rather than byte-by-byte in Python. A run of fill bytes matches at
# its last 0xFF because the class excludes 0xFF. Don't write "\xff+": on a long
# run of 0xFF with no marker after it, the regex backtracks quadratically.
_MARKER = re.compile(rb"\xff([^\x00\x01\xd0-\xd8\xff])")


def jpeg_exceeds_scan_limit(
    data: bytes,
    max_scans: int = MAX_JPEG_SCANS,
    max_markers: int = MAX_JPEG_MARKERS,
    max_exif_segments: int = MAX_JPEG_EXIF_SEGMENTS,
) -> bool:
    """True if the first JPEG image in ``data`` has more than ``max_scans``
    SOS (start-of-scan) markers, more than ``max_exif_segments`` Exif APP1
    segments, or more than ``max_markers`` markers at all.

    Walks the marker structure: segment payloads are skipped by their length
    field, and entropy-coded data by searching for the next real marker. The
    walk stops at the first EOI, as libjpeg stops decoding there (MPO files
    hold further images that aren't decoded). Non-JPEG data returns False.
    """
    if not data.startswith(b"\xff\xd8"):
        return False

    scans = 0
    exif_segments = 0
    pos = 2
    for _ in range(max_markers):
        match = _MARKER.search(data, pos)
        if match is None:
            return False
        marker = match.group(1)[0]
        if marker == 0xD9:  # EOI
            return False
        if marker == 0xDA:  # SOS
            scans += 1
            if scans > max_scans:
                return True

        length_at = match.end()
        if length_at + 2 > len(data):
            return False
        segment_length = int.from_bytes(data[length_at : length_at + 2], "big")
        # Pillow treats an APP1 as Exif from its payload prefix alone.
        if marker == 0xE1 and data.startswith(b"Exif\x00\x00", length_at + 2):
            exif_segments += 1
            if exif_segments > max_exif_segments:
                return True
        # The length includes its own two bytes; guarantee forward progress.
        pos = length_at + max(segment_length, 2)

    return True


def check_raw_limits(image_bytes: bytes) -> Optional[str]:
    """Return a user-facing reason to reject ``image_bytes``, or None.

    Call this on the raw upload *before* ``Image.open``. Pillow's JPEG header
    parser walks every marker up to the first scan, with no segment limit, and
    joins repeated EXIF APP1 segments by copying the whole buffer each time
    (quadratic in the number of segments, with the GIL held). The marker and
    Exif segment caps here bound that walk. Non-JPEG data passes through.
    """
    if jpeg_exceeds_scan_limit(image_bytes):
        return "JPEG has too many progressive scans, markers or Exif segments"
    return None


def check_decode_limits(img: Image.Image, max_pixels: int) -> Optional[str]:
    """Return a user-facing reason to reject ``img`` before decoding, or None.

    ``img`` must be freshly opened and not yet loaded, from bytes that have
    already passed ``check_raw_limits``.
    """
    width, height = img.size
    if width * height > max_pixels:
        return f"Image exceeds maximum of {max_pixels // 1_000_000} megapixels"
    return None
