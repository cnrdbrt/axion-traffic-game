from __future__ import annotations

import json
import urllib.request
from typing import Any

FEED_URL = "https://raw.githubusercontent.com/william-ricchiuti/Live-Environment-Streams/v4.0.0/streams.geojson"


def importable_feeds(limit: int = 80) -> list[dict[str, Any]]:
    request = urllib.request.Request(FEED_URL, headers={"User-Agent": "AxionTrafficGame/0.1"})
    with urllib.request.urlopen(request, timeout=25) as response:
        payload = json.loads(response.read())
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for feature in payload.get("features", []):
        props = feature.get("properties") or {}
        if props.get("environment") != "traffic":
            continue
        url = str(props.get("url") or "").strip()
        url_type = str(props.get("url_type") or "").lower()
        if props.get("status") != "active":
            continue
        if not url.startswith(("http://", "https://")) or url_type not in {"hls", "mjpeg", "mp4"}:
            continue
        if url in seen:
            continue
        seen.add(url)
        # Intentionally discard geometry and all geographic fields.
        out.append({
            "name": str(props.get("name") or props.get("display_name") or "Traffic camera")[:160],
            "url": url,
            "urlType": url_type,
            "source": str(props.get("source_family") or "Live Environment Streams")[:100],
            "attribution": str(props.get("attribution") or "")[:240],
            "resolution": props.get("resolution"),
        })
        if len(out) >= max(1, min(limit, 250)):
            break
    return out


def normalize_url_type(url: str, supplied: str | None) -> str:
    candidate = (supplied or "").lower()
    if candidate in {"hls", "mjpeg", "mp4", "rtsp", "http"}:
        return candidate
    lowered = url.lower()
    if ".m3u8" in lowered:
        return "hls"
    if ".mp4" in lowered:
        return "mp4"
    return "mjpeg"
