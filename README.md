# Blissful Abodes — Cloud-Based Hotel Booking System

A modern, full-stack luxury hotel booking platform built with **Python Flask**, **Bootstrap 5**, **HTML5/CSS3/JS**, **PostgreSQL (Neon Free)** / **SQLite**, and **SMTP Email Notifications** (with optional AWS DynamoDB & SNS support).

---

## Zero-Budget Production Architecture (`₹0 / $0` Monthly Cost)

```mermaid
flowchart LR
    U["Guest / Staff / Admin Browser"] -->|"HTTPS (443)"| R["Render Free Web Service (Gunicorn + Flask)"]
    R -->|"psycopg + SSL (DATABASE_URL)"| PG["Neon PostgreSQL Free (or SQLite fallback)"]
    R -->|"SMTP TLS (smtplib)"| SMTP["Free SMTP Email (Guest Confirmations, Admin Alerts, Password Reset)"]
```

- **Hosting:** Render Free (`$0/month`) running `gunicorn --workers 2 --bind 0.0.0.0:$PORT --timeout 60 app:app`
- **Primary Database:** Neon PostgreSQL Free (`DATABASE_URL`), or automatic **SQLite** fallback (`instance/blissful_abodes.db`) for zero-config local development — **no AWS credentials required**.
- **Optional AWS Integration:** Existing `database/dynamodb.py` and `services/sns_service.py` remain intact when `DB_BACKEND=dynamodb` or `SNS_ENABLED=True` is explicitly set.

---

## Core Modules & Features

### Guest Module
- Registration, sign-in, sign-out, **Profile Management** (`/profile`), and **Forgot / Reset Password** (`/forgot-password`)
- Luxury homepage with floating date/category/guest search bar (`/`)
- Room browsing with multi-criteria search & availability filtering (`/rooms`)
- Room showcase with live nights + 12% hospitality tax calculator (`/rooms/<room_id>`)
- **Overlap & Duplicate Prevention** with thread-safe date-interval validation
- Printable **Booking Confirmation Receipt** (`/bookings/<booking_id>/confirmation`)
- Booking history & cancellation (`/my-bookings`)

### Staff Module (`/staff/login`, `/staff/dashboard`)
- Front-desk operations summary (Arrivals, Active Stays, Cleaning, Available)
- Filterable reservation table with **Check-In** (`Occupied`) and **Check-Out** (`Cleaning`)
- Live room availability & housekeeping status updates (`Available`, `Occupied`, `Cleaning`, `Maintenance`)

### Admin Module (`/admin/login`, `/admin/dashboard`)
- Revenue analytics (excluding cancelled bookings), occupancy rate, and Chart.js category revenue chart
- Full Room CRUD (`/admin/rooms`)
- Guest & Staff/Admin account management (`/admin/users`)
- Reservation monitoring & status updates (`/admin/bookings`)

---

## Security Controls
- **Password Hashing:** Salted `pbkdf2:sha256` via Werkzeug
- **Single-Use Expiring Reset Tokens:** SHA-256 hashed tokens stored in `password_resets`
- **CSRF Protection:** Per-session cryptographically random token verified with `hmac.compare_digest`
- **Role-Based Access Control (RBAC):** `@role_required(...)` decorators + dedicated portal login enforcement
- **Secure Cookies & Headers:** `HttpOnly`, `SameSite=Lax`, `Secure` when `HTTPS_ENABLED=True`, `HSTS`, `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`

---

## Local Setup & Testing (Windows PowerShell)

```powershell
# 1. Activate virtual environment
.\.venv\Scripts\Activate.ps1

# 2. Install dependencies
pip install -r requirements.txt

# 3. Copy .env.example to .env (no AWS keys required!)
Copy-Item .env.example .env

# 4. Initialize database tables & seed sample data (SQLite by default, or PostgreSQL if DATABASE_URL is set)
python -m database.seed_data

# 5. Run automated tests
python -m unittest discover -s tests -v

# 6. Run locally
python app.py
```

Open `http://127.0.0.1:5000` in your browser.

### Sample Seeded Accounts (change defaults in production!)
- **Admin (`/admin/login`):** `admin@blissfulabodes.com` / `Admin@1234`
- **Staff (`/staff/login`):** `staff@blissfulabodes.com` / `Staff@1234`
- **Guest (`/login`):** `guest@blissfulabodes.com` / `Guest@1234`

---

## Render Free Deployment (`$0 / ₹0` per month)

1. Push repository to GitHub (`.env` and `backups/` stay excluded via `.gitignore`).
2. Create a free PostgreSQL database on **Neon** (`https://neon.tech`, `$0/month`) and copy its `postgresql://...` connection string.
3. In **Render Dashboard**, deploy using **Blueprint** (`render.yaml`) or a **Python 3 Web Service (Free Plan)**:
   - **Build Command:** `pip install -r requirements.txt`
   - **Start Command:** `gunicorn --workers 2 --bind 0.0.0.0:$PORT --timeout 60 app:app`
   - **Health Check Path:** `/health`
4. Add environment variables in Render Dashboard:
   - `DATABASE_URL` = your Neon PostgreSQL connection string *(optional: if omitted, SQLite runs as ephemeral fallback)*
   - `SECRET_KEY` = auto-generated or long random string
   - `FLASK_ENV` = `production`, `FLASK_DEBUG` = `False`, `HTTPS_ENABLED` = `True`
   - **Optional SMTP Email** (`SMTP_HOST`, `SMTP_PORT=587`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_FROM_EMAIL`, `SMTP_USE_TLS=True`, `ADMIN_EMAIL`) for booking confirmation emails, admin alerts, and password resets.
5. Verify live health at `https://<your-app>.onrender.com/health`.
