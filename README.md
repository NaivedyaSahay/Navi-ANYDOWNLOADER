# VeloFetch — Universal Public Media Downloader

**Live App:** https://velofetch-media-downloader.onrender.com

A production-ready, mobile-first web application for extracting metadata and downloading publicly accessible video and audio links using **FastAPI**, **`yt-dlp`**, **`ffmpeg`**, **React**, **Tailwind CSS**, and **Framer Motion**, packaged as a single deployable Docker container.

> **Public Links Only:** No user logins, cookies, or DRM circumvention are implemented. Private, login-walled, age-restricted, or DRM-protected links return a clean error banner.

---

## Architecture

- **Single Container (`Dockerfile`)**
  - **Stage 1 (`node:22-alpine`):** Builds the React + Vite + Tailwind CSS + Framer Motion UI into static assets.
  - **Stage 2 (`python:3.11-slim`):** Installs `ffmpeg`, FastAPI, `uvicorn`, and the latest `yt-dlp`, serves the built frontend directly from `./static`, and exposes port `8000`.
- **API Endpoints**
  - `POST /api/info` — Strictly validates HTTP/HTTPS URLs (blocking `localhost`, loopback, link-local/IMDS, and private IP ranges to prevent SSRF) and returns sanitized title, thumbnail, duration, source domain, and available video/audio options.
  - `GET /api/download` — Streams direct progressive formats via `StreamingResponse` when available, or merges/transcodes with `yt-dlp` + `ffmpeg` into `/tmp/<uuid>.<ext>`, streams with `Content-Disposition: attachment`, and immediately deletes temporary files via FastAPI `BackgroundTasks`.
  - `GET /api/progress/{job_id}` — Server-Sent Events (SSE) stream for real-time download and FFmpeg processing progress.
  - `GET /api/health` — Lightweight container health check (`{"status": "ok"}`).

---

## One-Click & Container Deployment

### Deploy to Koyeb

1. Open the [Koyeb Deploy Console](https://app.koyeb.com/apps/new?type=git) or click below:

   [![Deploy to Koyeb](https://www.koyeb.com/static/images/deploy/button.svg)](https://app.koyeb.com/deploy?name=velofetch-media-downloader&type=git&repository=github.com/NaivedyaSahay/Navi-ANYDOWNLOADER&branch=main&builder=dockerfile&ports=8000;http;/)

2. Ensure **Builder** is set to **Dockerfile**, **Port** is `8000`, and **Health check path** is `/api/health`.
3. Deploy — Koyeb will build the multi-stage image and serve both the UI and API from one URL.

### Deploy to Render

1. Open the [Render Dashboard](https://dashboard.render.com/select-repo?type=web) or click below:

   [![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/NaivedyaSahay/Navi-ANYDOWNLOADER)

2. Select **Web Service** -> choose `NaivedyaSahay/Navi-ANYDOWNLOADER` -> set **Language / Runtime** to **Docker**.
3. Set **Health Check Path** to `/api/health`. Render automatically injects `PORT`, which the container `CMD` honors (`${PORT:-8000}`).

---

## Local Development

### Backend (FastAPI)

```bash
cd backend
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

> **Note:** `ffmpeg` must be available on your `PATH` (or installed via `apt`/`brew`/`winget`) for merging DASH video/audio streams and extracting audio.

### Frontend (React + Vite)

```bash
cd frontend
npm install
npm run dev
```

Vite dev server runs on `http://localhost:5173` and proxies `/api/*` requests to `http://127.0.0.1:8000`.

### Production Docker Run

```bash
docker build -t velofetch-downloader .
docker run --rm -p 8000:8000 velofetch-downloader
```

Open `http://localhost:8000` in your browser.
