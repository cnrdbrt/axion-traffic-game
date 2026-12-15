# Axion Traffic Game

Independent live-camera traffic over/under game, designed to sit beside Axion RGS rather than pretending that a camera event is a slot spin.

## Included in this development prototype

- Full-screen player UI based on the supplied gameplay references: camera preview, green virtual crossing line, large vehicle counter, countdown, bet list, stake control, Under/Over buttons and balance.
- Operator controls to add a public HTTP(S) feed, import a feed catalogue, enable a camera, calibrate its virtual line, set the outcome threshold, odds and round timers.
- FastAPI round API with timed betting/capture phases, integer minor-unit accounting, unique bet IDs, demo ledger transactions, automatic void/refund when the stream or detector fails, and audit events.
- Vehicle counting service using YOLO tracking (ByteTrack) and a configurable virtual crossing line. A vehicle track is counted once per round.
- Demo camera source and a public feed catalogue importer. Imported feeds are disabled until checked and configured. The importer keeps attribution but discards geometry and geographic metadata.
- Docker Compose deployment with the HTTP port bound to localhost by default.
- GitHub Actions checks for Python syntax, rules/storage/wallet/feed tests, and frontend JavaScript syntax.

## Run locally

    python -m venv .venv
    . .venv/bin/activate
    pip install -r requirements.txt
    uvicorn app.main:app --reload --port 8000

Open http://localhost:8000. Development mode starts a synthetic feed and a demo player. The first YOLO launch may download model weights.

## Docker

    cp .env.example .env
    docker compose up --build -d

Compose maps localhost port 8092 to container port 8000; place an authenticated reverse proxy in front before exposing it.

## Camera catalogue and calibration

Use the operator panel to import up to 80 feeds from the pinned Live Environment Streams catalogue, or add an individual public URL. Imported items stay disabled. Enable a selected camera only after checking its stream, then adjust the X1/Y1/X2/Y2 virtual-line coordinates in normalized frame coordinates (0 to 1). No map, GPS, latitude/longitude, or geographic verification is used.

The importer only accepts entries marked active traffic streams and stores the source attribution. It does not import feature geometry. Manually entered camera URLs are checked to reject localhost, private, loopback and reserved IP destinations. Imported feeds are checked again before enabling.

## Important boundaries

The default wallet is a local demo ledger, not a production wallet integration. Real Axion RGS sessions and wallet debit/credit/refund are not connected in this repository yet. The service refuses demo betting when AXION_TRAFFIC_ENV is production; demo mode must remain false in production. This is not a real-money release.

Feed catalogue entries are public stream references, not a grant to redistribute or commercially exploit footage. The importer discards geographic metadata. Do not enable a feed until its endpoint is reachable and appropriate for the intended environment.

The first version uses a single-process SQLite store and one active camera detector. It is a functional development prototype, not a horizontally scaled or certified wagering platform. Operator/admin routes require AXION_TRAFFIC_ADMIN_TOKEN when AXION_TRAFFIC_ENV is production.

## Checks

    python -m compileall -q app tests
    pytest -q
    node --check web/app.js

The repository CI runs these checks automatically on pushes to main and pull requests.
