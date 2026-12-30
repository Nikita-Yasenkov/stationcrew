"""Office files are ZIP folders. A tiny one can unpack to many gigabytes, so this measures it before anything else opens it."""

from __future__ import annotations

import struct
import zipfile
import zlib
from pathlib import Path

LIMIT = 200_000_000  # bytes, unpacked. A sheet with a million filled cells needs about 40 million.
CHUNK = 1 << 20


def fits(path: Path) -> bool:
    """False when the file unpacks to more than LIMIT. The sizes written in a ZIP can be wrong, so it is really unpacked, and thrown away."""
    left = LIMIT
    with path.open("rb") as fh:
        try:
            entries = zipfile.ZipFile(fh).infolist()
        except (zipfile.BadZipFile, NotImplementedError, ValueError):
            return path.stat().st_size <= LIMIT  # not a ZIP: an old .xls, one with a password, or damaged. The viewer says so.
        for entry in entries:
            fh.seek(entry.header_offset)
            head = fh.read(30)
            if len(head) < 30 or not head.startswith(b"PK\3\4"):
                continue
            fh.seek(sum(struct.unpack("<HH", head[26:30])), 1)
            if entry.compress_type != zipfile.ZIP_DEFLATED:
                left -= max(entry.file_size, entry.compress_size)
            else:
                # To its own end, not to the end the ZIP claims it has.
                out, data = zlib.decompressobj(-15), b""
                while left >= 0 and not out.eof and (data := out.unconsumed_tail or fh.read(CHUNK)):
                    try:
                        left -= len(out.decompress(data, CHUNK))
                    except zlib.error:
                        break
            if left < 0:
                return False
    return True
