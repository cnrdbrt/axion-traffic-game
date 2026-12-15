import io
import json
import urllib.request

from app.feeds import importable_feeds


def test_importer_keeps_only_active_traffic_and_discards_geodata(monkeypatch):
    payload = {
        "features": [
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [12.0, 55.0]},
                "properties": {
                    "environment": "traffic",
                    "status": "active",
                    "url": "https://example.com/live.m3u8",
                    "url_type": "hls",
                    "name": "Road camera",
                    "source_family": "Demo source",
                    "attribution": "Demo attribution",
                },
            },
            {
                "type": "Feature",
                "geometry": None,
                "properties": {
                    "environment": "traffic",
                    "status": "offline",
                    "url": "https://example.com/offline.m3u8",
                    "url_type": "hls",
                },
            },
            {
                "type": "Feature",
                "geometry": None,
                "properties": {
                    "environment": "weather",
                    "status": "active",
                    "url": "https://example.com/weather.m3u8",
                    "url_type": "hls",
                },
            },
        ]
    }
    raw = json.dumps(payload).encode()
    monkeypatch.setattr(urllib.request, "urlopen", lambda *args, **kwargs: io.BytesIO(raw))

    result = importable_feeds(limit=10)

    assert len(result) == 1
    assert result[0]["url"] == "https://example.com/live.m3u8"
    assert result[0]["attribution"] == "Demo attribution"
    assert "coordinates" not in result[0]
    assert "geometry" not in result[0]
    assert "latitude" not in result[0]
