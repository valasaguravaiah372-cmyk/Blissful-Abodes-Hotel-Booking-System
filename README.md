# Blissful Abodes — Cloud-Based Hotel Booking System

A modern, full-stack luxury hotel booking platform built with **Python Flask**, **Bootstrap 5**, **HTML5/CSS3/JS**, and **AWS Cloud Services** (**DynamoDB**, **SNS**, **IAM**, and **EC2**).

---

## Architecture Overview

```mermaid
flowchart LR
    U["Guest / Staff / Admin Browser"] -->|"HTTPS / HTTP (443 / 80)"| N["Nginx Reverse Proxy (EC2)"]
    N -->|"/static/*"| S["Static CSS / JS / Images"]
    N -->|"Proxy -> 127.0.0.1:8000"| G["Gunicorn + Flask App"]
    G -->|"IAM Role: BlissfulAbodesEC2Role"| DB["AWS DynamoDB (Users, Rooms, Bookings)"]
    G -->|"IAM Role: BlissfulAbodesEC2Role"| SNS["AWS SNS (BlissfulAbodesNotifications)"]
```

---

## Core Modules & Features

### Guest Module
- Registration, sign-in, sign-out, and **Profile Management** (`/profile` + password change)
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
- **CSRF Protection:** Per-session cryptographically random token verified with `hmac.compare_digest` on every state-changing request
- **Role-Based Access Control (RBAC):** `@role_required(...)` decorators + dedicated portal login enforcement
- **Secure Cookies & Headers:** `HttpOnly`, `SameSite=Lax`, optional `Secure` when `HTTPS_ENABLED=True`, `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`
- **Least-Privilege AWS IAM:** Scoped strictly to `BlissfulAbodes_*` DynamoDB tables/GSIs and `BlissfulAbodesNotifications` SNS topic (`deploy/iam-policy.json`)

---

## Project Structure

```text
blissful-abodes/
├── app.py                        # Flask app factory, logging, CSRF & security headers
├── config.py                     # Environment config & hotel business constants
├── requirements.txt              # Python dependencies (Flask, boto3, Gunicorn, Waitress)
├── .env.example                  # Safe environment template
├── .gitignore
├── README.md
├── database/
│   ├── dynamodb.py               # DynamoDB table definitions, Decimal conversion & CRUD
│   └── seed_data.py              # Idempotent table creator & sample hotel data seeder
├── services/
│   ├── security.py               # Password hashing, CSRF, input validation & RBAC
│   ├── auth_service.py           # Auth, registration & profile management
│   ├── room_service.py           # Room search, filtering & CRUD
│   ├── booking_service.py        # Overlap/duplicate prevention & reservation lifecycle
│   ├── user_service.py           # Admin user/staff management
│   ├── analytics_service.py      # Revenue & occupancy analytics
│   └── sns_service.py            # AWS SNS booking, staff & admin notifications
├── routes/
│   ├── main_routes.py            # Homepage (/) & health endpoint (/health)
│   ├── auth_routes.py            # Login portals, register, logout & profile
│   ├── guest_routes.py           # Rooms, booking, confirmation receipt & history
│   ├── staff_routes.py           # Staff dashboard, check-in/out & room status
│   └── admin_routes.py           # Admin analytics, room CRUD, users & bookings
├── templates/                    # Bootstrap 5 + Jinja2 HTML templates
├── static/                       # Custom CSS, JS & luxury hotel SVG artwork
├── deploy/                       # IAM policy, systemd unit, Nginx conf & EC2 bootstrap
└── tests/                        # Automated end-to-end test suite
```

---

## Local Setup & Testing (Windows PowerShell)

```powershell
# 1. Activate virtual environment
.\.venv\Scripts\Activate.ps1

# 2. Install dependencies
pip install -r requirements.txt

# 3. Copy .env.example to .env and add your IAM dev keys + SNS Topic ARN
Copy-Item .env.example .env

# 4. Create DynamoDB tables & seed sample data
python -m database.seed_data

# 5. Run automated tests (uses in-memory DynamoDB mock)
python -m unittest discover -s tests -v

# 6. Run locally
python app.py
```

Open `http://127.0.0.1:5000` in your browser.

### Sample Seeded Accounts
- **Admin (`/admin/login`):** `admin@blissfulabodes.com` / `Admin@1234`
- **Staff (`/staff/login`):** `staff@blissfulabodes.com` / `Staff@1234`
- **Guest (`/login`):** `guest@blissfulabodes.com` / `Guest@1234`

---

## AWS Production Deployment Summary

1. **IAM:** Create policy from `deploy/iam-policy.json` (`BlissfulAbodesAppPolicy`) and attach to EC2 IAM role **`BlissfulAbodesEC2Role`**.
2. **SNS:** Create Standard topic **`BlissfulAbodesNotifications`**, add Email subscription, and click **Confirm subscription**.
3. **EC2:** Launch Ubuntu 24.04 LTS (`t2.micro`/`t3.micro`) with `BlissfulAbodesEC2Role` attached and Security Group inbound rules for SSH (`22`, My IP), HTTP (`80`), and HTTPS (`443`).
4. **Deploy:** Copy project to `/var/www/blissful-abodes`, run `deploy/ec2-setup.sh` (or configure `systemd` + Nginx manually), verify `http://<EC2_IP>/health?check=aws`, and enable HTTPS via Certbot (`sudo certbot --nginx -d yourdomain.com`).
