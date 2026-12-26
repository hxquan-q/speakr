"""The date directory of an OSS object key (a YYYY-MM-DD path segment).

An OSS key such as ``recordings/<device>/2026-12-24/<name>.wav`` carries the
recording day as a directory.  Only complete, calendar-valid segments before
the file name count; the last such segment wins.
"""

import re
from datetime import date

_DATE_SEGMENT = re.compile(r'^\d{4}-\d{2}-\d{2}$')


def date_dir_of_key(key):
    """The last valid YYYY-MM-DD directory segment before the file name, or None."""
    if not isinstance(key, str) or not key:
        return None
    for segment in reversed(key.split('/')[:-1]):
        if not _DATE_SEGMENT.match(segment):
            continue
        try:
            date.fromisoformat(segment)
        except ValueError:
            continue
        return segment
    return None
