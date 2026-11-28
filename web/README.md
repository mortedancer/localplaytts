# LocalPlayTTS — web UI

Russian: [README.ru.md](README.ru.md). The default interface language is English; switch to Russian in Settings (`ru`). Sample play text in fixtures and mock data stays in Russian — that is content, not UI.

A local SPA (React + Vite + TypeScript). By default it talks to a mock API of the same shapes as spec §5; to use the real backend, set `VITE_API_URL`.

Ports: dev **4100**, preview **4174**. Do not use 4173, 8787, 5090, or 3181–3183. The backend listens on **4120** by default.

## Start (Windows and Linux)

In the `web` directory:

```bat
npm install
npm run dev
```

Open http://127.0.0.1:4100

Build and preview the production bundle:

```bat
npm run build
npm run preview
```

Tests (markup and the xAI confirmation dialog):

```bat
npm test
```

Screenshots (needs Google Chrome and a built `dist`):

```bat
npm run build
npm run shots
python scripts/compare-shots.py
```

Layout-vs-build comparisons are written to `../shots/compare_<screen>.png`.

## Connecting to the backend

By default the UI uses the built-in mock (`VITE_USE_MOCK` is unset and `VITE_API_URL` is empty). To talk to FastAPI:

```bat
set VITE_API_URL=http://127.0.0.1:4120
set VITE_USE_MOCK=false
npm run dev
```

On Linux/macOS: `VITE_API_URL=http://127.0.0.1:4120 VITE_USE_MOCK=false npm run dev`.

When `../docs/openapi.json` is present, run `npm run gen:api`. The client types already match the §5 fields (snake_case).

## xAI

The interface never makes live xAI requests. The key is stored locally and, after it is saved, is never shown in full — only a mask.
