# BWC Task Manager

Internal operations platform for Because We Can. Staff manage tasks, projects,
contacts, companies, payments, cars, documents, calendar, approvals, and team
chat. Access is scoped to a 5-level hierarchy (Admin > Pillar > Manager > Head >
Agent): each user only sees resources in their own branch of the tree.

Production: [app.becausewecan.gr](https://app.becausewecan.gr)

## Stack

| Layer | Tech |
| --- | --- |
| Backend | FastAPI 0.115, Python 3.11, SQLAlchemy 2, Alembic, PostgreSQL |
| Frontend | Next.js 16 (App Router, `output: 'export'`), React 19, TypeScript, Tailwind CSS v4 |
| Auth | JWT access + server-side refresh tokens (passwords are admin-controlled only) |
| Hosting | Render — backend web service + frontend static site, auto-deploy from `main` |

## Local setup

### Backend

```bash
cd backend
python3.11 -m venv .venv
# Windows: .venv\Scripts\activate
source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
cp .env.example .env   # then set DATABASE_URL and JWT_SECRET_KEY
alembic upgrade head
uvicorn app.main:app --reload
```

API: http://localhost:8000 (Swagger at `/docs`)

Seed helpers (run from `backend/`): `python scripts/create_admin.py` (requires
`ADMIN_INITIAL_PASSWORD`), plus `scripts/seed_pages.py` and
`scripts/seed_departments.py`.

Tests: `python -m pytest tests/ -v`

### Frontend

```bash
cd frontend
echo 'NEXT_PUBLIC_API_URL=http://localhost:8000' > .env
npm ci
npm run dev -- --port 3001
```

App: http://localhost:3001 (port 3000 may already be in use)

Login field is `username_or_email` (`POST /auth/login`). Local admin (if you
created it): see `backend/README.md`.

## Deploy

There is no `render.yaml` in this repo. Both Render services auto-deploy from
`main`.

- **Backend** (Web Service, root dir `backend`): bind `0.0.0.0:$PORT`. The
  Render start command **must** be:

  ```bash
  uvicorn app.main:app --host 0.0.0.0 --port $PORT --proxy-headers --forwarded-allow-ips="*"
  ```

  Migrations run on boot (`alembic upgrade head` in the app lifespan). Uploads
  live on the Render disk at `/var/data` (`UPLOAD_DIR=/var/data/uploads`).

- **Frontend** (Static Site, root dir `frontend`): build `npm install && npm run build`,
  publish directory `out`. Set `NEXT_PUBLIC_API_URL` to the backend origin.

GitHub Actions CI runs pytest (with Postgres) and frontend lint / typecheck /
`next build` on pull requests and pushes to `main`. Enable branch protection
on `main` to require those checks.

See `backend/README.md` and `AGENTS.md` for API details, hierarchy rules, and
product constraints.
