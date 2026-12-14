# Login and Registration System

A beginner-friendly full-stack account application with registration, login
activity tracking, a dedicated Admin Section, and a private SQL workspace. The
frontend is React and Vite; the backend is FastAPI, SQLAlchemy, and SQLite.
Passwords are hashed before storage. Registration and login confirmations are
shown in the app, with optional email delivery through Gmail SMTP.

## Technology stack

| Area | Technologies |
| --- | --- |
| Frontend | JavaScript (ES modules), React 18, React DOM, React Router 7, CSS |
| Frontend tooling | Node.js, npm, Vite 8, `@vitejs/plugin-react` |
| Backend | Python, FastAPI, Uvicorn, Pydantic 2, SQLAlchemy 2 |
| Database | SQLite by default; other SQLAlchemy-compatible databases require a driver |
| Authentication | bcrypt password hashing, PyJWT bearer tokens |
| Configuration | `python-dotenv` loads `.env` |
| Notifications | Optional EmailJS browser notifications or Gmail SMTP confirmations; optional AWS SNS helper |

SQLite is included with Python. The default setup needs no separate database
server, AWS account, or SMTP account.

## Project layout

- `backend/main.py` starts the API and defines registration, login, and admin routes.
- `backend/database.py` configures SQLAlchemy, sessions, and database migrations.
- `backend/models.py` defines the users table.
- `backend/schemas.py` validates request data and response shapes.
- `backend/auth.py` hashes passwords and verifies login credentials.
- `backend/tokens.py` creates and validates JWT access tokens.
- `backend/workspace.py` runs restricted SQL in each user's private SQLite file.
- `backend/notifications.py` sends optional Gmail SMTP confirmations in background tasks and contains an optional AWS SNS helper.
- `backend/rate_limiter.py` limits repeated failed login attempts in this app process.
- `backend/tests/` contains the Python `unittest` suite.
- `backend/requirements.txt` lists Python dependencies.
- `.env.example` is the template for local environment configuration.
- `frontend/src/pages/` contains the login, registration, user workspace, and admin dashboard views.
- `frontend/src/pages/AdminDashboard.jsx` displays login activity and role controls for administrators.
- `frontend/src/components/api.js` sends JSON requests and handles expired sessions.
- `frontend/src/App.jsx` handles navigation, session state, and the shared layout.
- `frontend/src/style.css` styles the responsive interface.

## Requirements

- Windows, macOS, or Linux.
- Python 3.10 or later, including `pip`. On Windows, the `py` launcher is convenient.
- Node.js 20.19 or later, or Node.js 22.12 or later, with npm (required by Vite 8).
- Internet access for the initial Python and npm dependency installs.
- A modern browser.
- No separate SQLite installation or notification-provider account is needed.

Backend dependencies include FastAPI, Uvicorn, SQLAlchemy, Pydantic with email
validation, bcrypt, python-dotenv, PyJWT, and boto3 for an optional provider
helper. See [`backend/requirements.txt`](./backend/requirements.txt) and
[`frontend/package.json`](./frontend/package.json) for exact dependency versions
and scripts.

## Environment configuration

From the project root, copy the example file to `.env`.

PowerShell:

```powershell
Copy-Item .env.example .env
py -c "import secrets; print(secrets.token_urlsafe(32))"
```

macOS/Linux (bash):

```bash
cp .env.example .env
python3 -c "import secrets; print(secrets.token_urlsafe(32))"
```

Paste the generated value into `.env` as `JWT_SECRET_KEY`. The backend refuses
to start if the secret is missing, shorter than 32 characters, or still the
example placeholder. Keep `.env` private and never commit real secrets.

| Variable | Required | Default | Purpose |
| --- | --- | --- | --- |
| `JWT_SECRET_KEY` | Yes | None | Signs access tokens; use a private random value of at least 32 characters. |
| `ADMIN_EMAIL` | No | Empty | If explicitly set, this email is promoted to administrator at startup, registration, or successful login. |
| `DATABASE_URL` | No | `sqlite:///./users.db` | SQLAlchemy database connection. The relative SQLite path is based on the backend working directory. |
| `SMS_DEFAULT_COUNTRY_CODE` | No | `+91` | Country prefix stored with the registered mobile number. |
| `SMTP_HOST` | No | `smtp.gmail.com` | Gmail SMTP server address. |
| `SMTP_PORT` | No | `587` | SMTP submission port using STARTTLS. |
| `SMTP_USER` | No | Empty | Gmail address used to authenticate and receive confirmations. |
| `SMTP_PASSWORD` | No | Empty | 16-character Gmail App Password; never use your account password. |
| `SMTP_FROM_EMAIL` | No | `SMTP_USER` | Sender address for confirmation messages. |

Admin promotion is disabled when `ADMIN_EMAIL` is empty. To enable it, set
`ADMIN_EMAIL=admin@example.com` (or your chosen account address) in `.env`.
To enable registration and login confirmation emails, set `SMTP_USER` to your
Gmail address and `SMTP_PASSWORD` to a 16-character Gmail App Password. Leave
both values blank to safely skip email delivery in local or test mode;
`SMTP_FROM_EMAIL` defaults to `SMTP_USER`.

### Browser email notifications with EmailJS

EmailJS can send registration and login confirmations directly from the
frontend without configuring backend SMTP. Set up the EmailJS template to use
the `to_email`, `event_type`, and `timestamp` template parameters.

1. Create a free EmailJS account, then add an email service and a template.
   Set the template's recipient to `{{to_email}}` and use `{{event_type}}` and
   `{{timestamp}}` in the message.
2. Copy `frontend/.env.example` to `frontend/.env`, then fill in the EmailJS
   Service ID, Template ID, and Public Key. These frontend variables are
   public; do not put private credentials in them.
3. Restart the Vite development server and register or log in again. EmailJS
   sends confirmations to the account's registered email. Leave all three
   values blank to skip browser email safely. If backend SMTP is also
   configured, both providers can send a confirmation.

## Install and run the backend

Open a terminal in the project root. Create and activate a virtual environment,
install the packages, then start the API from the `backend` directory.

PowerShell:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r backend\requirements.txt
Set-Location backend
python -m uvicorn main:app --reload --host 127.0.0.1 --port 8000
```

macOS/Linux (bash):

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r backend/requirements.txt
cd backend
python -m uvicorn main:app --reload --host 127.0.0.1 --port 8000
```

The API is at <http://127.0.0.1:8000> and interactive documentation is at
<http://127.0.0.1:8000/docs>. The default SQLite database is
`backend/users.db` when the API is started from the `backend` directory.

In a second terminal, from the project root, install and start the frontend.

PowerShell:

```powershell
Set-Location frontend
npm install
npm run dev
```

macOS/Linux (bash):

```bash
cd frontend
npm install
npm run dev
```

Open <http://127.0.0.1:5173>. Stop either development server with `Ctrl+C`.
Run `deactivate` to leave the Python virtual environment.

## How to test

1. Start both servers using the commands above.
2. Choose **Create one**, enter a valid email, a 10-digit mobile number, and a
   password of at least 8 characters twice.
3. Submit the form and confirm the success message appears in the app.
4. Sign in with the registered email or mobile number and password. Each
   successful login is recorded. Normal accounts open the User Workspace;
   administrator accounts open the Admin Section. Email is sent only when
   EmailJS or SMTP is configured; SMS is not sent.
5. Try a wrong password or duplicate registration to see the validation errors.
6. In the workspace, run the prefilled `CREATE TABLE notes ...` example, then:

   ```sql
   INSERT INTO notes (title) VALUES ('My first note');
   SELECT * FROM notes;
   ```

   Use **Refresh** to reload the table list, then **Sign out** to return to login.
7. Inspect API routes at <http://127.0.0.1:8000/docs>.

## API and authentication behavior

The API routes are `POST /register` and `POST /login`. Registration accepts
`email`, `mobile`, and `password`; login accepts `identifier` (email or mobile)
and `password`. Unknown accounts and incorrect passwords return the same
`401 Invalid credentials` response. Each successful login records the current
UTC time in `last_login_at` and increments `login_count` before returning a
token. Both columns are added automatically to existing SQLite user tables;
existing accounts start with `login_count` set to zero and no last-login time.
The role is loaded from the persisted account and cannot be selected by the
client.

An administrator is promoted only when `ADMIN_EMAIL` is explicitly configured.
Admins are routed to the `/admin` Administrator Section; regular users are
routed to the `/workspace` User Section. A non-admin visiting `/admin` is
redirected to `/workspace`. The sections use separate full-screen layouts and
do not link to each other in their navigation.

`GET /admin/users` returns all accounts ordered by last-login time descending,
with accounts that have never logged in last. Add
`?logged_in_only=true` to return only accounts with a recorded login. The
Administrator Section summarizes total registered users, logged-in users, and
active admins, and shows each account's ID, email, mobile, role, login count,
and last-login time. `POST /admin/users/{user_id}/role` promotes or demotes
another account. Both routes verify the administrator's current persisted role;
the dashboard disables role changes on the signed-in administrator's own account.

Registration stores the 10-digit `mobile` login value and its country-prefixed
form as `phone_number`. Existing users receive a default `user` role during
migration, and phone numbers are backfilled.

Successful login returns account details, the persisted role, and a bearer
access token; it never returns the password hash. Tokens use HS256, require a
configured secret of at least 32 characters, and expire after 30 minutes. The
frontend stores the token in memory only, not in local or session storage.
Refreshing the page signs the user out. An authenticated `401` clears the
in-memory session and returns the user to login with an expiry notice.

The app allows five failed login attempts per identifier and client IP in a
15-minute window. This limit is in memory in one server process; production
deployments with multiple workers should use shared storage and operational
monitoring.

## Personal SQL workspaces

The backend creates a separate SQLite database at
`backend/workspaces/user_<id>.db` for each account. The user ID comes from the
signed token, not a request parameter. Workspace endpoints require
`Authorization: Bearer <access-token>`.

The `/workspace` User Section is a full-screen SQL Studio. Its 50-pixel top
bar shows the signed-in account, active `user_<id>.db` file, and the
`Max 200 rows · 2s timeout` limits. The table explorer is in a 260-pixel
sidebar; the main area stacks a line-numbered SQL editor above the scrollable
results pane. The editor takes 46% of that area and the results pane the
remaining 54%. Results include row numbers, `NULL` badges, and elapsed request
time. Use **Run Query** or press `Ctrl+Enter` (`Cmd+Enter` on macOS). On narrow
screens the table explorer stacks above the editor and results.

The editor accepts one statement at a time: `SELECT`, `CREATE`, `ALTER`, `DROP`,
`INSERT`, `UPDATE`, or `DELETE`. SQL comments are ignored during validation.
The SQLite authorizer allows only the required query, data, and table actions;
it denies `PRAGMA`, file attachment, transactions, and extension-loading
functions. Each workspace is capped at 5 MiB, results are limited to 200 rows,
and SQL execution is limited to two seconds. This is a practice editor for the
account's own workspace, not a connection to arbitrary database servers.

## Database configuration

SQLite is used by default. To use another compatible database, set
`DATABASE_URL` in `.env`, install the matching driver, and provide valid
credentials. For example, a MySQL URL has this form:

```text
mysql+pymysql://user:password@localhost/database_name
```

Do not put real credentials in source control. For SQLite, set a custom path
with a URL such as `sqlite:///./users.db`.

## Run backend tests

From the project root, after installing backend requirements:

PowerShell:

```powershell
python -m unittest discover -s backend\tests -v
```

macOS/Linux (bash):

```bash
python3 -m unittest discover -s backend/tests -v
```

The suite covers JWT startup validation, login activity tracking and migration,
admin filtering and authorization, workspace isolation and sandbox restrictions,
in-app confirmations, optional SMTP email tasks, and rate limiting. Notification
tests mock provider calls and do not send real messages.
