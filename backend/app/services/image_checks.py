"""Checks on the bytes of a downloaded camera image.

A downloaded file is untrusted: it may be an error page, a cut-off picture or
something made to use up memory. Before a frame is stored as usable, its
bytes pass two checks (Phase 4 contract, section 7.3):

- md5_hex(): the MD5 checksum of the bytes. It is compared with the MD5 the
  source published and with the camera's previous frame (a camera that stands
  still sends the same picture again). MD5 is used here as a checksum only,
  not for security.
- inspect_jpeg(): is this a complete JPEG picture of a sane size? It uses the
  Pillow library (imported as PIL).

How inspect_jpeg() works, and why in this order:

1. Open the bytes as JPEG only. This reads just the header (the first few
   hundred bytes), which holds the width and the height.
2. Refuse a picture with too many pixels BEFORE any decoding. "Decoding" means
   turning the compressed file into pixels in memory; a tiny file can claim a
   huge size (a "decompression bomb").
3. verify(), then open the bytes AGAIN and load() them. load() decodes the
   whole picture, and it is the only step that finds a file that was cut off.

Only the worker and the hand-started commands import this module. The API
process never does (it must not load PIL: contract, section 2.6).
"""

import hashlib
import io
import warnings
from dataclasses import dataclass
from typing import Final

from PIL import Image, UnidentifiedImageError

# The three reasons a check can fail. Fixed words only: a Pillow message is
# never stored, because it can hold a memory address.
_REASON_NOT_JPEG: Final[str] = "not a jpeg"
_REASON_TOO_MANY_PIXELS: Final[str] = "too many pixels"
_REASON_CANNOT_DECODE: Final[str] = "cannot be decoded: "


@dataclass(frozen=True, slots=True)
class ImageCheck:
    """What inspect_jpeg() found."""

    ok: bool
    width: int | None  # known whenever the header could be read, also when not ok
    height: int | None
    reason: str | None  # None when ok


def md5_hex(data: bytes) -> str:
    """32 lower-case hex digits of the MD5 of data (a checksum, not a security use)."""
    return hashlib.md5(data, usedforsecurity=False).hexdigest()


def inspect_jpeg(data: bytes, *, max_pixels: int) -> ImageCheck:
    """Check untrusted bytes: a complete JPEG with at most max_pixels pixels (STO-5).

    Never raises: every problem comes back as an ImageCheck with ok False.
    """
    width: int | None = None
    height: int | None = None
    try:
        # Pillow only WARNS about a picture above its own pixel limit. Inside
        # this block the warning is turned into an error, so that it stops
        # the check. (Only the image job of the worker runs this code, one
        # frame at a time.)
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)

            # formats=["JPEG"]: a PNG or any other format is refused at once.
            with Image.open(io.BytesIO(data), formats=["JPEG"]) as image:
                if image.format != "JPEG":
                    return ImageCheck(ok=False, width=None, height=None, reason=_REASON_NOT_JPEG)
                header_width, header_height = image.size
                if header_width < 1 or header_height < 1:
                    return ImageCheck(ok=False, width=None, height=None, reason=_REASON_NOT_JPEG)
                width, height = int(header_width), int(header_height)
                # The size comes from the header; nothing was decoded yet.
                if width * height > max_pixels:
                    return ImageCheck(
                        ok=False, width=width, height=height, reason=_REASON_TOO_MANY_PIXELS
                    )
                image.verify()

            # verify() leaves the object unusable, so the bytes are opened a
            # second time for the full decode.
            with Image.open(io.BytesIO(data), formats=["JPEG"]) as image:
                image.load()
    except UnidentifiedImageError:
        # Not a picture at all (an error page, JSON, empty bytes) or not a JPEG.
        return ImageCheck(ok=False, width=None, height=None, reason=_REASON_NOT_JPEG)
    except (Image.DecompressionBombError, Image.DecompressionBombWarning):
        return ImageCheck(ok=False, width=width, height=height, reason=_REASON_TOO_MANY_PIXELS)
    except Exception as exc:
        # A cut-off or damaged file (OSError from load(), for example). Only
        # the class name is kept.
        return ImageCheck(
            ok=False,
            width=width,
            height=height,
            reason=_REASON_CANNOT_DECODE + type(exc).__name__,
        )
    return ImageCheck(ok=True, width=width, height=height, reason=None)
