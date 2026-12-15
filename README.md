# Axion Traffic Game

Independent live-camera traffic over/under game, designed to sit beside Axion RGS rather than pretending that a camera event is a slot spin.

## Included in this first implementation

- Full-screen player UI inspired by the supplied gameplay references: camera preview, vehicle counter, countdown, bet list, stake control, Under/Over buttons and balance.
- Operator panel to open rounds, pick a feed, set the half-step threshold, betting window, count duration and odds.
- FastAPI backend with round state transitions, integer minor-unit accounting, idempotent demo-wallet transactions, refunds on invalid capture, and audit events.
- Vehicle counting service using YOLO tracking (ByteTrack) and a configurable virtual crossing line. Tracks are counted once per round.
- Demo camera source and a public feed catalogue importer. Imported feeds are disabled until checked and configured.
- Docker Compose deployment with the HTTP port bound to localhost by default.

## Run locally

    python -m venv .venv
    . .venv/bin/activate
    pip install -r requirements.txt
    uvicorn app.main:app --reload --port 8000

Open http://localhost:8000. Development mode starts a synthetic feed and a demo player. The first YOLO launch may download model weights.

## Docker

    cp .env.example .env
    docker compose up --build -d

Compose maps localhost port 8092 to container port 8000. Put an authenticated reverse proxy in front before exposing it.

## Important boundaries

The default wallet is a local demo wallet, not a production wallet integration. This repository does not yet debit or settle through the Axion RGS wallet. This is not a real-money release.

Feed catalogue entries are public stream references, not a grant to redistribute or commercially exploit footage. The importer discards geographic metadata. Do not enable a feed until its endpoint is reachable and appropriate for the intended environment.

The first version uses a single-process SQLite store and one active camera detector. It is a functional development prototype, not a horizontally scaled or certified wagering platform. Operator/admin routes require AXION_TRAFFIC_ADMIN_TOKEN when AXION_TRAFFIC_ENV=production.
