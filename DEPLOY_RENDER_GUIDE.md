# TraceLayer – Render deployment (Vercel bundle-size workaround)

## Why the Vercel deployment failed
Vercel packaged the combined Python requirements (Streamlit + Plotly + pandas + NumPy + scikit-learn) into a serverless function, producing a 549.41 MB bundle. That exceeds the 500 MB limit. TraceLayer is a stateful FastAPI + Streamlit application with scheduler/background pipeline execution and file/database storage, so deploying the whole application as a single Vercel function is not the right architecture.

## Recommended deployment
Use Render Blueprint from this repository ZIP/Git repository. `render.yaml` defines two containers:
- **tracelayer-api**: private API service, persistent disk mounted at `/var/data`, database and uploaded pipeline/dataset storage there.
- **tracelayer-dashboard**: public Streamlit web service, uses the API's internal service address.

Separate dependency lists and Dockerfiles prevent dashboard-only Streamlit/Plotly from being installed into the API container.

## Deploy steps
1. Upload/push this extracted project to a GitHub repository (do not upload `.env`, real secrets, or local `storage`).
2. Open Render Dashboard → **New** → **Blueprint** and connect the repository.
3. Render reads `render.yaml`. Confirm the two services and persistent disk. The blueprint uses paid `starter` plans and a 1 GB disk; change plan/disk settings only if you understand persistence requirements.
4. When prompted for `TRACELAYER_DASHBOARD_PASSWORD`, set a strong password. Keep it private.
5. Wait for both services to finish deploying. Open the dashboard service URL.
6. If dashboard cannot reach API, confirm its `TRACELAYER_API_URL` is set to `http://tracelayer-api:10000` (Render internal service address) and redeploy.
7. Check API health from the internal network or Render logs. API health route is `/health`; API docs route `/docs` is internal-only in this blueprint.

## Important security limitation
TraceLayer can execute uploaded pipeline code in a subprocess; process separation is **not a security sandbox**. The API is configured as a private Render service, and the dashboard includes a shared-password gate when `TRACELAYER_DASHBOARD_PASSWORD` is configured. This is only a basic demo gate, not full user accounts or role-based access control. Do not host sensitive data or grant access to untrusted users.

## Vercel
Vercel is not recommended for the full TraceLayer application. Splitting dependencies may lower the bundle size but does not solve the serverless constraints around persistent SQLite/files, long-running pipeline subprocesses, or APScheduler. Use Render for the full demo stack. If you only want a static frontend on Vercel, TraceLayer's Streamlit dashboard cannot be served as a static site.

## Local run
Windows: `start_windows.bat` (or `python run.py` after installing requirements). For local all-in-one development, keep the original `requirements.txt`.
