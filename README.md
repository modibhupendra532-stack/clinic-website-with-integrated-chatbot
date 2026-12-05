# Dr. Leena Srivastava Dental Clinic Website

Production-ready Flask website with appointment and enquiry storage, an admin dashboard, privacy/terms pages, local SEO metadata, WhatsApp links, and a configurable LLM chat API.

## Setup

```powershell
cd "C:\mlops project 2"
py -m pip install -r requirements.txt
Copy-Item .env.example .env
# Edit .env and set FLASK_SECRET_KEY and ADMIN_PASSWORD before starting.
py app.py
```

Open `http://127.0.0.1:5000`.

## Environment variables

- `FLASK_SECRET_KEY`: Strong random Flask session secret.
- `ADMIN_PASSWORD`: Admin dashboard password.
- `LLM_API_KEY`: Optional OpenAI API key. The chat falls back to a safe clinic-specific responder when absent.
- `LLM_MODEL`: Optional chat model; defaults to `gpt-4o-mini`.
- `LLM_PROVIDER`: Reserved provider setting. The included implementation is provider-compatible with an OpenAI chat completions endpoint.

## Admin

Open `/admin/login`. Set a strong `ADMIN_PASSWORD` in `.env` before logging in. Admin login is disabled until a password is configured.

## Deployment

### Vercel

Vercel detects the root `app.py` Flask entrypoint and installs `requirements.txt`. Add `FLASK_SECRET_KEY` and `ADMIN_PASSWORD` in the Vercel project's environment variables, then redeploy. Vercel's writable `/tmp` is used for SQLite when `VERCEL` is set, which avoids startup failures caused by writing beside deployed source files.

**Important:** `/tmp` is temporary serverless storage. Appointment and enquiry records stored there are not durable and may disappear between function instances. Configure a persistent hosted database before accepting real patient requests. For a persistent local or mounted SQLite database, set `DATABASE_PATH` to its writable file path. For concurrent production traffic, use PostgreSQL.

### Other hosts

Set environment variables outside the repository, use HTTPS, and serve with a production WSGI server. SQLite is suitable for a small initial deployment only when its file is on persistent storage. Verify clinic hours, qualifications, offered services, and patient testimonial permissions before launch.
