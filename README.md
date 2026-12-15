# Axion Traffic Game

Independent traffic over/under game service for Axion RGS. This initial implementation adds a responsive Spanish player frontend, an operations console, a public traffic-feed importer, YOLO + ByteTrack vehicle tracking, a round lifecycle, local demo wallet and audit events.

## Run locally

\`\`\`bash
cp .env.example .env
docker compose up --build
\`\`\`

Open http://localhost:8092. In the operations console, add a camera with URL \`simulation://traffic\` to test the UI and round lifecycle without an external feed. To use a public stream, import the catalog or add an HTTP/HLS/MJPEG URL manually.

For Python development: \`pip install -r requirements.txt && uvicorn app.main:app --reload\`.

## Included

- Full-screen CCTV-inspired game UI: round countdown, vehicle count, Over/Under choices, stake controls, live bets, balance and round history.
- Operations console: feed selection, camera catalog import, manual URL entry, half-count threshold, betting/count windows and odds.
- Live Environment Streams catalog importer. It retains camera name, URL and stream type, deliberately discarding geographic metadata.
- OpenCV ingestion, YOLO vehicle detection and ByteTrack IDs. Each track is counted once when its centroid crosses the configured virtual line.
- Round states: betting_open → live → settling → settled. Feed/detector failures void the round and refund accepted stakes.
- Integer minor-unit accounting, idempotency keys and audit events.
- Docker Compose binds the service to 127.0.0.1:8092.

## API

\`GET /healthz\`, \`GET /api/v1/game\`, \`GET /api/v1/cameras\`, \`POST /api/v1/cameras\`, \`POST /api/v1/cameras/import\`, \`POST /api/v1/rounds\`, \`POST /api/v1/bets\`, \`GET /api/v1/rounds\`, \`GET /api/v1/rounds/{id}\`, \`GET /api/v1/preview.mjpg\`, \`GET /api/v1/detector\`, \`GET /api/v1/admin/audit\`.

Admin routes accept \`X-Admin-Token\` when \`AXION_TRAFFIC_ADMIN_TOKEN\` is configured.

## Integration boundary

The included wallet is local and demo-only. It is not yet connected to Axion RGS sessions or its operator wallet. Production use still requires the RGS session/wallet adapter, a production database, secrets, monitoring and calibrated detector verification. The simulation source is only for UI/lifecycle testing and must never be treated as evidence for a wager.

No map or geospatial feature is included. Public availability of a camera stream does not grant rights to the underlying video; preserve operator attribution and terms.
