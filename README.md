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

Set environment variables outside the repository, use HTTPS, and serve with a production WSGI server. SQLite is suitable for a small initial deployment but move to PostgreSQL for concurrent production traffic. Verify clinic hours, qualifications, offered services, and patient testimonial permissions before launch.
