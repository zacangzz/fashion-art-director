# mise en scène — Fashion AI Studio

Deterministic creative studio and image generation pipeline built on the Google GenAI Interactions API. It transforms moodboard references and creative direction into reproducible 4K visual assets using `gemini-4-hydrogen` for vision analysis and `gemini-nano-banana-3` for image generation and inpainting.

---

## Live Production Deployment

| Service | Endpoint URL | Description |
|---|---|---|
| Production Web App | [https://ai-art-director-prod.web.app](https://ai-art-director-prod.web.app) | Global Firebase Hosting CDN and edge routing |
| Cloud Run Backend | [https://fashion-art-director-1012864945903.asia-southeast1.run.app](https://fashion-art-director-1012864945903.asia-southeast1.run.app) | Auto-scaling FastAPI service (`asia-southeast1`) |
| Studio Observability | [https://ai-art-director-prod.web.app/observability](https://ai-art-director-prod.web.app/observability) | Admin-only audit logs, traces, cost metrics, and database explorer |
| API Health Check | [https://ai-art-director-prod.web.app/health](https://ai-art-director-prod.web.app/health) | Live service health check (`200 OK`) |

---

## 4-Step Studio Workflow

```text
Step 01 — Art Direction
  Upload 1–5 moodboard images or PDFs plus a starting prompt (or skip via Direct Photo Ingestion).
  Extract 9-category visual levers, detect prompt conflicts, and generate 4 concurrent baseline candidates.
    │
    ▼
Step 02 — Adjust
  • Refinement Chat: Seed-locked conversational editing, background references, and 3D camera/lighting staging.
  • Canvas Inpainting: Brush binary masks (#FFFFFF edit / #000000 preserve) for localized spot edits.
    │
    ▼
Step 03 — Scene
  • Wardrobe Studio: Segment lookbook sheets into garment cards, upscale to 4K, and drop numbered pins (①②③).
  • Props Studio: Segment or upload standalone props, place bounding boxes, and compose objects with scene lighting.
    │
    ▼
Step 04 — Export
  Upscale and restore a 4K master, download PNG/JPEG/WebP files, or export an 8-preset production ZIP bundle.
```

- **Step 01 (Art Direction)**: Analyze moodboards into a structured Master Prompt and editable tags, then render 4 baseline seeds concurrently. Use Direct Photo Ingestion to start directly from an existing photograph.
- **Step 02 (Adjust)**: Refine iterations through multi-turn chat with optional background harmonization and 3D spatial camera staging, or switch to Canvas Inpainting for pixel-masked edits.
- **Step 03 (Scene)**: Compose multiple wardrobe items or scene props onto any generation with spatial pin/box grounding and contact shadows.
- **Step 04 (Export)**: Run neural 4K restoration and download a 1-click ZIP bundle containing the original master, 8 publication presets (`4:5`, `9:16`, `~1.85:1`, `1:1`, `~1.8:1`, 4K UHD landscape, 4K portrait, 4K square), and a `manifest.json` lineage record.

---

## Architecture & Security

- **Google GenAI Interactions API**: `gemini-4-hydrogen` (`thinking_level="low"`) drives vision extraction, conflict checks, and spatial grounding. A unified `IMAGEN_MODEL` variable configures generation, refinement, inpainting, and upscaling, defaulting to `gemini-nano-banana-3` with optional `gemini-nano-banana-2.1`, `gemini-3-pro-image`, and `gemini-3.1-flash-lite-image` (`1K`).
- **Color Constancy**: Reference images pass through lossless PNG/WebP encoding with calibrated sRGB ICC profiles to avoid YUV 4:2:0 chroma drift across turns.
- **Storage & Signed Media Delivery**: Binary assets store in Google Cloud Storage (`gs://ai-art-director-prod-store`) or local `STORAGE_DIR`. The `/api/images/{file_path:path}` route enforces canonical path checks, HMAC-SHA256 expiring signatures (`exp` and `sig`), a safe MIME allowlist (`PNG`, `JPEG`, `WEBP`, `PDF`), and `X-Content-Type-Options: nosniff`.
- **Persistence**: Cloud Firestore stores state across 13 collections (`users`, `generations`, `moodboards`, `conversations`, `background_references`, `wardrobe_items`, `composition_assignments`, `prop_items`, `prop_assignments`, `telemetry_events`, `usage_daily`, `model_pricing`, `currency_rates`). `firestore.rules` blocks all direct client reads and writes.
- **Auth, Spend Caps & Observability**: Firebase Auth (Google OAuth and Email/Password) enforces invite/whitelist approval (`ADMIN_EMAILS`), supports admin user proxying, validates uploads up to 20 MiB by magic bytes, enforces per-user daily spend limits (`DAILY_SPEND_CAP_USD`, returning HTTP `429`), and restricts `/observability` and `/api/telemetry/*` to admins.

---

## Project Layout

```text
├── src/
│   ├── app/
│   │   ├── api/         # FastAPI route handlers (generation, moodboard, wardrobe, props, export, auth, telemetry)
│   │   ├── auth/        # Firebase ID token verification, whitelist gating, daily spend cap checks
│   │   ├── db/          # Firestore persistence layer and composite query helpers
│   │   ├── prompts/     # System and template prompt files loaded at runtime
│   │   ├── schemas/     # Pydantic request and response models
│   │   ├── services/    # Core AI orchestration (vision, image generator, generation, wardrobe, props, export, storage)
│   │   └── utils/       # Interactions client, HMAC signing, upload validation, image utils, pricing, telemetry
│   └── frontend/        # React + Vite SPA (`Gallery Lumina` theme, split vendor and lazy observability chunks)
├── scripts/             # User CLI (`manage_users.py`), load tester (`load_test.py`), build freshness check
├── tests/               # Backend Pytest suite using FakeFirestoreClient and mocked Interactions responses
└── docs/                # Product requirements, technical spec, database schema, and prompt reference
```

---

## Local Development Setup

### Prerequisites

- **Python 3.11+** with [`uv`](https://docs.astral.sh/uv/)
- **Node.js 22+** with [`pnpm`](https://pnpm.io/) (v10)
- A **Google AI Studio API key** ([aistudio.google.com](https://aistudio.google.com/app/apikey))

### 1. Configure Environment Variables

Copy the example file and add your API key:

```bash
cp .env.example .env
```

| Variable | Default | Purpose |
|---|---|---|
| `GEMINI_API_KEY` | — | Google AI Studio API key |
| `VISION_MODEL` | `gemini-4-hydrogen` | Vision analysis and spatial grounding model |
| `IMAGEN_MODEL` | `gemini-nano-banana-3` | Image generation, refinement, inpainting, and upscaling model |
| `DAILY_SPEND_CAP_USD` | `20.0` | Per-user daily UTC spend cap (`HTTP 429` when exceeded) |
| `ADMIN_EMAILS` | `""` | Comma-separated bootstrap administrator emails |
| `ENVIRONMENT` | `local` | Runtime environment (`local` disables GCS when unset; `production` hides API docs) |
| `DEBUG` | `False` | Enables verbose debug logging when `True` |
| `STORAGE_DIR` | `./storage` | Local fallback directory for image assets |
| `GCP_PROJECT_ID` | `image-gen-studio-local` | Google Cloud / Firestore project ID |
| `GCS_BUCKET` | `image-gen-studio-local-bucket` | Google Cloud Storage bucket name |

### 2. Start the Backend Server

```bash
uv sync
uv run uvicorn app.main:app --app-dir src --host 127.0.0.1 --port 7860 --reload
```

### 3. Start the Frontend Dev Server

Open a second terminal:

```bash
cd src/frontend
pnpm install
pnpm run dev
```

Open `http://localhost:5173` in your browser. Vite proxies `/api/*` requests to `http://127.0.0.1:7860`.

### 4. Manage Whitelist Users (Optional)

Use the admin CLI script to list or pre-approve accounts in Firestore:

```bash
uv run python scripts/manage_users.py list
uv run python scripts/manage_users.py add --email director@fashionstudio.com --role admin --status approved
uv run python scripts/manage_users.py update --email user@fashionstudio.com --status disabled
uv run python scripts/manage_users.py remove --email user@fashionstudio.com
```

---

## Testing

### Backend (Pytest)

```bash
uv run pytest
```

### Frontend (Vitest)

```bash
cd src/frontend
pnpm test
```

### Live Load Test

```bash
uv run python scripts/load_test.py
```

---

## CI/CD & Deployment

Pushes to `main` trigger `.github/workflows/deploy.yml` via **Workload Identity Federation (WIF)**:

1. Run Pytest (`uv run pytest`) and Vitest (`pnpm test`).
2. Build the multi-stage Docker container (Node 22 frontend build + Python 3.11 non-root runtime) and deploy to Cloud Run.
3. Build the production Firebase Hosting bundle and deploy Firestore rules, indexes, and hosting assets.

### Manual CLI Deployment

```bash
# 1. Deploy Cloud Run backend
gcloud run deploy fashion-art-director \
  --project=ai-art-director-prod \
  --region=asia-southeast1 \
  --source=. \
  --service-account=studio-runner@ai-art-director-prod.iam.gserviceaccount.com \
  --set-secrets="GEMINI_API_KEY=GEMINI_API_KEY:latest" \
  --update-env-vars="GCP_PROJECT_ID=ai-art-director-prod,GCS_BUCKET=ai-art-director-prod-store,ENVIRONMENT=production,DAILY_SPEND_CAP_USD=20.0" \
  --memory=2Gi \
  --cpu=2 \
  --timeout=300 \
  --allow-unauthenticated

# 2. Build and deploy Firebase rules, indexes, and hosting
cd src/frontend && pnpm run build && cd ../..
npx -y firebase-tools@13 deploy --project=ai-art-director-prod --only firestore:rules,firestore:indexes,hosting
```

---

## Documentation

- [Product Requirements Document](docs/PRD.md): Product goals, workflow journeys, and cloud architecture.
- [Technical Specifications](docs/SPEC.md): Firestore collections, API endpoints, and CI/CD specification.
- [Prompts Reference](docs/prompts_doc.md): System instructions and templating design.
- [Design System](DESIGN.md): Gallery Lumina visual hierarchy, typography, and spacing tokens.
- [Lessons Learned](LESSONS.md): Gemini Interactions API behavior, resolution limits, and color constancy notes.
- [Repository Guidelines](AGENTS.md): Engineering conventions for backend, frontend, and documentation.
