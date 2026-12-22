# SAP-Cloud Deployment Guide

This guide covers local Docker Compose development and cloud deployment using **Vercel** (frontend) paired with **Render** or **Fly.io** (FastAPI backend).

## 1. Environment Templates

Copy the example files (never commit real API keys):

```bash
cp sap-cloud/backend/.env.example sap-cloud/backend/.env
cp sap-cloud/frontend/.env.example sap-cloud/frontend/.env.local
```

### Backend variables (`sap-cloud/backend/.env.example`)
| Variable | Default | Purpose |
| --- | --- | --- |
| `GEMINI_API_KEY` | *(empty)* | Optional Gemini API key. If unset (and no other LLM key is set), `/agent/run` uses deterministic solver-in-the-loop mode. |
| `SAP_LLM_PROVIDER` | `gemini` | Optional explicit provider (`gemini`, `openai`, `anthropic`, `openrouter`). |
| `SAP_LLM_MODEL` | `gemini-3.5-flash-lite` | Optional model override. |
| `ALLOWED_ORIGINS` | `http://localhost:3000,http://127.0.0.1:3000` | Comma-separated CORS origins allowed to call the FastAPI API. |
| `PORT` | `8000` | HTTP server listen port. |

### Frontend variables (`sap-cloud/frontend/.env.example`)
| Variable | Default | Purpose |
| --- | --- | --- |
| `NEXT_PUBLIC_API_URL` | `http://localhost:8000` | Base URL of the FastAPI backend (baked into the Next.js bundle at build time). |

## 2. Local Docker Compose

Run from `sap-cloud/`:

```bash
docker compose up --build
```

- Backend API: `http://localhost:8000` (`/health`, `/docs`)
- Frontend Studio: `http://localhost:3000`

## 3. Deploy Backend

### Option A: Render (`sap-cloud/render.yaml`)
1. Connect `Nabilvisi/AYTABZ` in the Render Dashboard.
2. Create a Blueprint (or Web Service using Docker) with:
   - Docker Context: `sap-cloud`
   - Dockerfile Path: `sap-cloud/backend/Dockerfile`
   - Health Check Path: `/health`
3. Set environment variables:
   - `ALLOWED_ORIGINS`: your deployed Vercel URL (e.g., `https://your-app.vercel.app`)
   - `GEMINI_API_KEY`: *(optional)* your Gemini API key
   - `SAP_LLM_PROVIDER=gemini`
   - `SAP_LLM_MODEL=gemini-3.5-flash-lite`

### Option B: Fly.io (`sap-cloud/fly.toml`)
Run from `sap-cloud/` so `shared/python` is included in the Docker build context:

```bash
fly launch --no-deploy --config fly.toml
fly secrets set ALLOWED_ORIGINS="https://your-app.vercel.app" GEMINI_API_KEY="your-key-optional"
fly deploy --config fly.toml
```

## 4. Deploy Frontend (Vercel)

`sap-cloud/frontend/vercel.json` configures Next.js builds and security headers.

1. Import `Nabilvisi/AYTABZ` in Vercel.
2. Set **Root Directory** to `sap-cloud/frontend`.
3. Add environment variable:
   - `NEXT_PUBLIC_API_URL`: your deployed backend URL (e.g., `https://sap-cloud-backend.onrender.com` or `https://sap-cloud-api.fly.dev`)
4. Deploy. Update `ALLOWED_ORIGINS` on the backend to include the resulting Vercel domain.
