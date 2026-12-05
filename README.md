# Dr. Leena Srivastava Dental Clinic Website

Production-ready Flask website with appointment and enquiry storage, an admin dashboard, privacy/terms pages, local SEO metadata, WhatsApp links, and a configurable LLM chat API.

## Setup

```powershell
cd "C:\mlops project 2"
py -m pip install -r requirements.txt
Copy-Item .env.example .env
# Edit .env and set FLASK_SECRET_KEY, ADMIN_EMAIL, and ADMIN_PASSWORD before starting.
py app.py
```

Open `http://127.0.0.1:5000`.

## Environment variables

- `FLASK_SECRET_KEY`: Strong random Flask session secret.
- `ADMIN_EMAIL`, `ADMIN_NAME`, `ADMIN_PASSWORD`: Create the initial admin account on first startup when that email is not already registered. Use a unique password of at least 16 characters. The password is hashed before storage; changing these variables does not reset an existing account's password.
- `COOKIE_SECURE=1`: Set when hosting behind HTTPS on a platform other than Vercel.
- `LLM_API_KEY`: Optional OpenAI API key. The chat falls back to a safe clinic-specific responder when absent.
- `LLM_MODEL`: Optional chat model; defaults to `gpt-4o-mini`.
- `LLM_PROVIDER`: Reserved provider setting. The included implementation is provider-compatible with an OpenAI chat completions endpoint.
- `FIREBASE_DATABASE_URL`: Optional Realtime Database URL. When set, appointments, enquiries, and chat logs use Firebase instead of SQLite.
- `GOOGLE_APPLICATION_CREDENTIALS`: Path to a Firebase service-account JSON file; alternatively use `FIREBASE_SERVICE_ACCOUNT_JSON` as a protected environment secret. Credentials are required when Firebase is enabled.

### Firebase Realtime Database

The target database is `https://clinic-with-chatbot-default-rtdb.firebaseio.com`. To enable it, set `FIREBASE_DATABASE_URL` to that URL and configure server-side credentials. For local development, create a service-account key in Firebase Console under **Project settings → Service accounts**, keep the file outside the repository, and set `GOOGLE_APPLICATION_CREDENTIALS` to its path. In deployment, use the host's secret manager or its application-default credentials. The app uses the Firebase Admin SDK, so credentials stay on the server and must never be added to frontend code or committed. Grant the service account only the database access this app needs. With no Firebase URL configured, the app continues to use SQLite.

Firebase mode stores records under `appointments`, `enquiries`, and `chat_logs`. Existing SQLite records are not copied automatically; migrate them separately if they need to appear in Firebase.

## Accounts, roles, and clinic dashboard

Patients can register at `/signup`; registration always assigns the patient role. Staff and admin access must be granted by an existing admin in `/admin`. The initial admin is created from `ADMIN_EMAIL` and `ADMIN_PASSWORD` only when that email is not already present in the SQLite users table. Sign-in activity, account roles, and the clinic equipment inventory are stored in SQLite at `DATABASE_PATH` (or `/tmp/clinic.db` on Vercel), independently from Firebase appointments. Device status and cumulative usage hours are entered manually; this is inventory tracking, not live device telemetry.

Use persistent storage for `DATABASE_PATH` before deploying accounts or staff access: Vercel's `/tmp` is ephemeral, so accounts, roles, sign-in history, and device inventory there can disappear. SQLite database backups and access should be protected because it contains account information.

## Admin

Open `/signin` to access your account. The initial administrator signs in with the `ADMIN_EMAIL` and `ADMIN_PASSWORD` used when the account was first created. `/admin/login` redirects to the new sign-in page.

## Deployment

### Vercel

Vercel detects the root `app.py` Flask entrypoint and installs `requirements.txt`. Add `FLASK_SECRET_KEY`, `ADMIN_EMAIL`, and `ADMIN_PASSWORD` in the Vercel project's environment variables, then redeploy. To use Firebase, also set `FIREBASE_DATABASE_URL` and add `FIREBASE_SERVICE_ACCOUNT_JSON` as a protected environment variable. Vercel's writable `/tmp` is used for SQLite when `VERCEL` is set, which avoids startup failures caused by writing beside deployed source files.

**Important:** `/tmp` is temporary serverless storage. Appointment and enquiry records stored there are not durable and may disappear between function instances. Configure a persistent hosted database before accepting real patient requests. For a persistent local or mounted SQLite database, set `DATABASE_PATH` to its writable file path. For concurrent production traffic, use PostgreSQL.

### Other hosts

Set environment variables outside the repository, use HTTPS, and serve with a production WSGI server. SQLite is suitable for a small initial deployment only when its file is on persistent storage. Verify clinic hours, qualifications, offered services, and patient testimonial permissions before launch.
