"""The camera clock correction (meta.clock_offset_min): minutes added to every photo time of an outing.

A camera that writes its time zone into its photos (EXIF OffsetTimeOriginal) says what its clock was set to, so the
correction follows from the outing's location, trip by trip. What the owner typed beyond that (a clock that is simply
wrong) is remembered per camera, as is the whole correction for a camera that writes no zone."""
import re
from collections import Counter
from datetime import datetime
from zoneinfo import ZoneInfo

from export import tz_name

BEYOND = " (beyond its time zone)"


def exif_zone(exif):
    """Minutes east of UTC the camera's clock was set to, from an image's EXIF; None if it doesn't say."""
    ifd = exif.get_ifd(0x8769)
    for tag in (36881, 36880):  # OffsetTimeOriginal, OffsetTime
        m = re.fullmatch(r"([+-])(\d{2}):?(\d{2})", str(ifd.get(tag) or "").strip("\0 "))
        if m:
            return (-1 if m[1] == "-" else 1) * (int(m[2]) * 60 + int(m[3]))
    return None


def outing_zone(zones):
    """The zone most of the outing's timed photos carry, else None (one correction covers the whole outing)."""
    if not zones:
        return None
    z, n = Counter(zones).most_common(1)[0]
    return z if n * 2 > len(zones) else None


def zone_shift(meta):
    """Minutes from the camera's zone to the outing's, on its date; None when either is unknown."""
    cam, first = meta.get("camera_tz"), meta.get("first")
    if cam is None or not first:
        return None
    try:
        tz = tz_name(meta.get("lat"), meta.get("lng"))
    except (TypeError, ValueError):  # a half-typed coordinate
        return None
    if not tz:
        return None
    # to the clock that was showing: the day's zone rule at the photo's true instant
    utc = datetime.fromisoformat(first).replace(tzinfo=ZoneInfo("UTC")).timestamp() - cam * 60
    return round(datetime.fromtimestamp(utc, ZoneInfo(tz)).utcoffset().total_seconds() / 60) - cam


def correction(meta, cameras):
    """The correction for this outing when the owner hasn't typed one."""
    shift = zone_shift(meta)
    cam = meta["camera"]
    return cameras.get(cam, 0) if shift is None else shift + cameras.get(cam + BEYOND, 0)


def remember(meta, cameras):
    """Keep what the owner typed for the camera's next outings."""
    shift = zone_shift(meta)
    if shift is None:
        cameras[meta["camera"]] = meta["clock_offset_min"]
    else:
        cameras[meta["camera"] + BEYOND] = meta["clock_offset_min"] - shift
