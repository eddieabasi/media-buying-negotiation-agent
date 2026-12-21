# Media Buying Negotiation Agent

Multi-turn agent that negotiates media buys. A seller or peer agent sends an offer. The service checks campaign constraints, asks Gemini for a strategy, and replies with an accept, a counter-offer, or a walk-away. Every offer is signed, and every decision is written to the audit log.

The local MVP runs without Vertex AI, Cloud SQL, or Pub/Sub. Production uses Cloud Run, Cloud SQL for PostgreSQL, Pub/Sub, Secret Manager, and Vertex AI Gemini.

## Architecture

```
Seller agent / HTTP caller
        |
        +-- POST /negotiate
        +-- POST /a2a          A2A JSON-RPC message/send
        +-- GET  /sessions/{id}
        +-- GET  /health
        +-- GET  /.well-known/agent-card.json
        |
        v
Negotiation agent
   1. verify offer signature
   2. load or open the session
   3. hard constraint check (budget, CPM, quality, brand safety, flight, geo, type)
   4. Gemini strategy with bounded history
   5. guardrail the model decision against the constraints
   6. sign the response, persist the turn, publish the audit event
```

Stores and models are interfaces:

- `memory` sessions for local runs and tests; `postgres` for Cloud SQL
- mock Gemini for local runs and tests
- Vertex AI Gemini when `GEMINI_PROVIDER=vertex`
- Pub/Sub publish when `PUBSUB_ENABLED=true`; otherwise events stay in the structured log

Offer signatures use HMAC-SHA256 in `app/crypto/signing.py`. The signing key never enters prompts, API responses, or logs.

This service implements the negotiation profile of A2A: an agent card, `message/send` with a JSON data part, and `tasks/get` for session state. The same envelope is accepted by `POST /negotiate`.

## Local setup

Requires Python 3.12+ and [uv](https://docs.astral.sh/uv/).

```bash
uv sync
cp .env.example .env
uv run uvicorn app.main:app --host 0.0.0.0 --port 8080
```

```bash
curl -s http://127.0.0.1:8080/health
```

Run the sample multi-turn negotiation in process:

```bash
uv run python scripts/seed_example.py
```

## Example multi-turn flow

Campaign: US CTV, budget 15000, target CPM 28, max CPM 34, minimum quality 70, premium brand safety, flight in February 2026.

1. Seller offers CPM 42 for 500000 impressions. Estimated cost is 21000, which exceeds the budget, and the CPM exceeds the ceiling. The agent counters inside the constraints.
2. Seller counters at CPM 32 for 450000 impressions. Estimated cost is 14400. The mock strategy accepts when the offer is inside the hard constraints and the CPM is at or below the ceiling after at least one counter.
3. `GET /sessions/{id}` returns status `accepted`, both turns, and the signed messages.

The same turns are in `tests/fixtures/storyboard.json`.

## API

`POST /negotiate` starts or continues a negotiation. `POST /offers` is the same handler.

```json
{
  "idempotency_key": "storyboard-turn-1",
  "campaign": {
    "campaign_id": "cmp-sports-feb",
    "goal": "Reach US sports fans on connected TV in February",
    "max_budget": 15000,
    "target_cpm": 28,
    "max_cpm": 34,
    "min_quality_score": 70,
    "min_brand_safety": "premium",
    "allowed_inventory_types": ["ctv"],
    "allowed_geos": ["US"],
    "flight_start": "2026-02-01",
    "flight_end": "2026-02-28",
    "max_turns": 6
  },
  "message": {
    "message_id": "seller-offer-1",
    "type": "offer",
    "from_agent": "seller-northstar",
    "terms": {
      "cpm": 42,
      "impressions": 500000,
      "flight_start": "2026-02-01",
      "flight_end": "2026-02-28",
      "quality_score": 88,
      "brand_safety": "premium",
      "inventory_type": "ctv",
      "geo": "US"
    }
  }
}
```

Repeat `idempotency_key` to receive the original response. A later turn sends `session_id` on the message and omits `campaign`.

`POST /a2a` accepts an A2A JSON-RPC `message/send` whose data part is the same negotiation envelope. `tasks/get` returns the negotiation task for a session.

If `NEGOTIATION_API_TOKEN` is set, send `Authorization: Bearer <token>` or `X-Api-Token: <token>`. `/health` and the agent card stay open.

Inbound offers may be unsigned for local runs. If a signature is present, it must verify. Production requires a valid signature on every inbound offer.

## Configuration

| Variable | Local default | Purpose |
| --- | --- | --- |
| `APP_ENV` | `local` | `local`, `test`, or `production` |
| `SESSION_STORE` | `memory` | `memory` or `postgres` |
| `GEMINI_PROVIDER` | `mock` | `mock` or `vertex` |
| `PUBSUB_ENABLED` | `false` | Publish turn events to Pub/Sub |
| `DATABASE_URL` | empty | PostgreSQL URL, including Cloud SQL sockets |
| `DATABASE_URL_SECRET` | empty | Secret Manager resource if `DATABASE_URL` is unset |
| `GOOGLE_CLOUD_PROJECT` | empty | Required for Vertex and Pub/Sub |
| `GOOGLE_CLOUD_LOCATION` | `us-central1` | Vertex region |
| `GEMINI_MODEL` | `gemini-2.5-flash` | Strategy model |
| `PUBSUB_TOPIC` | `media-buying-negotiation-turns` | Turn event topic |
| `NEGOTIATION_SIGNING_KEY` | empty | HMAC key for offer signatures |
| `NEGOTIATION_SIGNING_KEY_SECRET` | empty | Secret Manager resource for the signing key |
| `NEGOTIATION_API_TOKEN` | empty | Optional bearer token |
| `NEGOTIATION_API_TOKEN_SECRET` | empty | Secret Manager resource for the API token |

No credentials are hardcoded. Production injects `DATABASE_URL`, `NEGOTIATION_SIGNING_KEY`, and `NEGOTIATION_API_TOKEN` from Secret Manager, and uses the Cloud Run service account for Vertex AI and Pub/Sub. Application Default Credentials are used. Do not bake a service-account key into the image.

Local and test runs may omit the signing key. The process then creates an ephemeral key and logs that signatures will not survive a restart. Production refuses to start without a signing key.

## Tests

```bash
uv sync
uv run pytest
```

Tests mock Gemini. They do not need GCP credentials, Vertex AI, Cloud SQL, or Pub/Sub. Coverage includes constraint checks, offer signatures, state transitions, strategy guardrails, API routes, A2A message handling, and a multi-turn storyboard.

## GCP deployment

These commands are documentation only. Creating Cloud SQL, Artifact Registry, Cloud Run, Pub/Sub, or Secret Manager resources can incur cost. This repository does not create them.

### IAM

Runtime service account, least privilege:

- `roles/cloudsql.client` — connect to the instance
- `roles/secretmanager.secretAccessor` — read the database URL, signing key, and API token
- `roles/aiplatform.user` — call Gemini
- `roles/pubsub.publisher` — publish turn events

Cloud Build / deployer, if you use the sample pipeline:

- `roles/run.admin`
- `roles/iam.serviceAccountUser` on the runtime service account
- `roles/artifactregistry.writer`

### Artifact Registry, secrets, Cloud SQL, and Pub/Sub

```bash
export PROJECT_ID=your-project
export REGION=us-central1

gcloud config set project "$PROJECT_ID"

gcloud services enable \
  run.googleapis.com \
  sqladmin.googleapis.com \
  secretmanager.googleapis.com \
  aiplatform.googleapis.com \
  artifactregistry.googleapis.com \
  pubsub.googleapis.com \
  cloudbuild.googleapis.com

gcloud artifacts repositories create media-buying-negotiation \
  --repository-format=docker \
  --location="$REGION"

gcloud iam service-accounts create media-buying-negotiation \
  --display-name="Media buying negotiation Cloud Run"

for ROLE in roles/cloudsql.client roles/secretmanager.secretAccessor roles/aiplatform.user roles/pubsub.publisher; do
  gcloud projects add-iam-policy-binding "$PROJECT_ID" \
    --member="serviceAccount:media-buying-negotiation@${PROJECT_ID}.iam.gserviceaccount.com" \
    --role="$ROLE"
done

gcloud sql instances create media-buying-negotiation-pg \
  --database-version=POSTGRES_16 \
  --tier=db-f1-micro \
  --region="$REGION"

gcloud sql databases create negotiation --instance=media-buying-negotiation-pg
gcloud sql users create negotiation --instance=media-buying-negotiation-pg --password=REPLACE_ME

gcloud pubsub topics create media-buying-negotiation-turns

printf '%s' "postgresql://negotiation:REPLACE_ME@/negotiation?host=/cloudsql/${PROJECT_ID}:${REGION}:media-buying-negotiation-pg" \
  | gcloud secrets create negotiation-database-url --data-file=-

python -c "import secrets; print(secrets.token_hex(32))" \
  | gcloud secrets create negotiation-signing-key --data-file=-

printf '%s' "REPLACE_WITH_A_LONG_RANDOM_TOKEN" \
  | gcloud secrets create negotiation-api-token --data-file=-
```

### Build and deploy to Cloud Run

```bash
export IMAGE="${REGION}-docker.pkg.dev/${PROJECT_ID}/media-buying-negotiation/media-buying-negotiation-agent:manual"

gcloud builds submit --tag "$IMAGE"

gcloud run deploy media-buying-negotiation-agent \
  --image="$IMAGE" \
  --region="$REGION" \
  --service-account="media-buying-negotiation@${PROJECT_ID}.iam.gserviceaccount.com" \
  --no-allow-unauthenticated \
  --add-cloudsql-instances="${PROJECT_ID}:${REGION}:media-buying-negotiation-pg" \
  --set-secrets="DATABASE_URL=negotiation-database-url:latest,NEGOTIATION_SIGNING_KEY=negotiation-signing-key:latest,NEGOTIATION_API_TOKEN=negotiation-api-token:latest" \
  --set-env-vars="APP_ENV=production,SESSION_STORE=postgres,GEMINI_PROVIDER=vertex,PUBSUB_ENABLED=true,GOOGLE_CLOUD_PROJECT=${PROJECT_ID},GOOGLE_CLOUD_LOCATION=${REGION},PUBSUB_TOPIC=media-buying-negotiation-turns"
```

`cloudbuild.yaml` is a sample pipeline for the same build and deploy. Wire a Cloud Build trigger only after the Artifact Registry repository, service account, secrets, Cloud SQL instance, and Pub/Sub topic exist.

To run tests on each pull request, use `.github/workflows/test.yml`, or point a Cloud Build trigger at a test step that runs `uv sync && uv run pytest`.

Call the private service with a Cloud Run identity token. When `NEGOTIATION_API_TOKEN` is set, also send that value in `X-Api-Token`, because `Authorization` is used by Cloud Run IAM:

```bash
curl -H "Authorization: Bearer $(gcloud auth print-identity-token)" \
  -H "X-Api-Token: $NEGOTIATION_API_TOKEN" \
  "$SERVICE_URL/health"
```

## Contributing

`main` is the protected branch. Use a focused branch, keep commits conventional, and open a pull request.

```bash
git checkout -b feature/negotiation-core
git commit -m "feat: implement A2A offer evaluation"
```

Examples:

- `feat: implement A2A offer evaluation`
- `feat: add multi-turn session state`
- `test: add negotiation storyboard tests`
- `chore: add Dockerfile and Cloud Build config`
- `docs: document example negotiation flow`

Run `uv run pytest` before opening the pull request.
