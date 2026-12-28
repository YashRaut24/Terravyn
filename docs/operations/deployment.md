# Deployment Guide (Render + Vercel + MongoDB Atlas + Sentry)

Terravyn ships ready-to-use manifests for separate **staging** and **production** environments:

| Component | Manifest | Host |
| --- | --- | --- |
| FastAPI API + Durable Worker | [`render.yaml`](../../render.yaml) | Render (Docker) |
| React SPA Frontend | [`frontend/vercel.json`](../../frontend/vercel.json) | Vercel |
| Database / Queue / Cache | [Backup & Restore Runbook](./mongodb-atlas-backup-restore.md) | MongoDB Atlas |
| Production Docker Compose | [`docker-compose.prod.yml`](../../docker-compose.prod.yml) | Any Docker host |
| CI & CD Pipelines | [`.github/workflows/ci.yml`](../../.github/workflows/ci.yml), [`.github/workflows/cd.yml`](../../.github/workflows/cd.yml) | GitHub Actions |

---

## 1. Provision Services

1. **MongoDB Atlas**:
   - Create separate databases (or clusters) for `terravyn_staging` and `terravyn_prod`.
   - Copy the SRV connection string into `MONGODB_URI`.
   - Follow [`mongodb-atlas-backup-restore.md`](./mongodb-atlas-backup-restore.md) to enable Cloud Backup.
2. **Sentry** *(optional)*:
   - Create two projects: `terravyn-backend` (FastAPI) and `terravyn-frontend` (React).
   - Set `SENTRY_DSN` (backend) and `VITE_SENTRY_DSN` (frontend).
3. **Render (API + Worker)**:
   - Connect the GitHub repo and apply [`render.yaml`](../../render.yaml) via **Blueprints**.
   - Fill secrets from [`.env.staging.example`](../../.env.staging.example) or [`.env.production.example`](../../.env.production.example) (`MONGODB_URI`, `GROQ_API_KEY`, `SEARCH_API_KEY`, `CORS_ORIGINS`, `SENTRY_DSN`).
   - Confirm `https://<api-url>/health/ready` returns `200 {"status": "ok", "checks": {"mongodb": "ok"}}`.
4. **Vercel (Frontend)**:
   - Import the repo with **Root Directory** set to `frontend` (or leave it empty to use the root [`vercel.json`](../../vercel.json)).
   - Set `VITE_API_BASE_URL=https://<api-url>` and optional `VITE_SENTRY_DSN`.
   - Deploy and copy the resulting Vercel URL into the API service's `CORS_ORIGINS`.

---

## 2. Configure GitHub Actions CD

In **GitHub → Settings → Environments**, create `staging` and `production` environments with:

- **Secrets**:
  - `RENDER_API_DEPLOY_HOOK` — Render deploy hook URL for `terravyn-api`
  - `RENDER_WORKER_DEPLOY_HOOK` — Render deploy hook URL for `terravyn-worker`
  - `VERCEL_TOKEN`, `VERCEL_ORG_ID`, `VERCEL_PROJECT_ID`
- **Variables**:
  - `APP_API_URL` — Public base URL of the API (used by the post-deploy `/health/ready` smoke check)

The CD workflow triggers automatically on `main` after `Terravyn CI` succeeds, or manually via **Actions → Terravyn CD → Run workflow** targeting `staging` or `production`.

*(If you deploy the backend and frontend onto a single VPS instead, use: `docker compose -f docker-compose.yml -f docker-compose.prod.yml --env-file .env.production up -d --build`.)*
