# What YOU Need To Do — Step by Step

This guide lists exactly what you must do on your machine. The agent code is already built; these steps get it running.

---

## Before You Start (one-time setup)

### 1. Install Docker Desktop
- Download: https://www.docker.com/products/docker-desktop/
- Install and **start Docker Desktop**
- Verify it works:
  ```powershell
  docker --version
  docker compose version
  ```

### 2. Install Python 3.11+
- Download: https://www.python.org/downloads/
- During install, check **"Add Python to PATH"**
- Verify:
  ```powershell
  python --version
  ```

---

## Every Time You Work on This Project

### Step 1: Open terminal in project folder

```powershell
cd "d:\ai agent"
```

### Step 2: Start the databases

```powershell
docker compose up -d
```

**Wait 30–60 seconds** for Postgres to seed demo data (750k rows).

Check they're healthy:
```powershell
docker compose ps
```

Both `db-tuner-main` and `db-tuner-sandbox` should show `healthy`.

### Step 3: Create Python virtual environment (first time only)

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

### Step 4: Create your `.env` file (first time only)

```powershell
copy .env.example .env
```

Default values work with Docker — no edits needed for the demo.

### Step 5: Run the agent

```powershell
.venv\Scripts\activate
python main.py run
```

### Step 6: Review the output

Open these folders:
- `output\reports\` — analysis of each slow query
- `output\migrations\` — SQL to apply (review before using!)
- `output\charts\` — before/after performance graphs
- `output\prs\` — PR description you can paste into GitHub

---

## When You're Ready to Use YOUR PostgreSQL

You said you'll provide PostgreSQL — here's what to give/configure:

### A. Connection details (put in `.env`)

```
DATABASE_URL=postgresql://USERNAME:PASSWORD@HOST:PORT/DATABASE
```

Example for local Postgres:
```
DATABASE_URL=postgresql://postgres:mypassword@localhost:5432/myapp
```

Keep sandbox separate (Docker is fine):
```
SANDBOX_DATABASE_URL=postgresql://tuner:tuner_secret@localhost:15433/saas_sandbox
```

### B. Enable slow query tracking on your DB

Run this SQL on your database (as admin):

```sql
CREATE EXTENSION IF NOT EXISTS pg_stat_statements;

-- PostgreSQL 15+: may need in postgresql.conf:
-- shared_preload_libraries = 'pg_stat_statements'
-- Then restart Postgres
```

### C. Create a read-only user (recommended)

```sql
CREATE USER tuner_readonly WITH PASSWORD 'choose_a_strong_password';
GRANT CONNECT ON DATABASE your_database TO tuner_readonly;
GRANT USAGE ON SCHEMA public TO tuner_readonly;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO tuner_readonly;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO tuner_readonly;
```

Use this user in `DATABASE_URL`.

### D. Generate some slow query data

The agent needs queries in `pg_stat_statements`. Either:
- Use your app normally until slow queries appear, OR
- Run `python main.py monitor` to see what's already tracked

### E. Adjust threshold if needed

In `.env`:
```
SLOW_QUERY_THRESHOLD_MS=200
```

Lower = catches more queries. Default is 500ms.

---

## Optional: Enable AI Reasoning

If you have an OpenAI API key, add to `.env`:

```
OPENAI_API_KEY=sk-your-key-here
OPENAI_MODEL=gpt-4o-mini
```

Without this, rule-based index detection still works.

---

## Troubleshooting

| Problem | Fix |
|---------|-----|
| `docker compose` fails | Start Docker Desktop first |
| `connection refused` on port 5432 | Run `docker compose up -d` and wait |
| No slow queries found | Run `python main.py run` (it warms demo queries automatically) |
| `pg_stat_statements` not found | Run `CREATE EXTENSION pg_stat_statements;` on your DB |
| Sandbox experiment fails | Ensure port 5433 is free; restart with `docker compose restart` |

---

## What to Send Me When You Need Help

1. Output of `python main.py status`
2. Output of `docker compose ps`
3. Any error message from `python main.py run`
4. Your `.env` with **passwords redacted**

---

## Your Checklist

- [ ] Docker Desktop installed and running
- [ ] Python 3.11+ installed
- [ ] `docker compose up -d` completed successfully
- [ ] `.venv` created and `pip install -r requirements.txt` done
- [ ] `.env` file created from `.env.example`
- [ ] `python main.py run` completed
- [ ] Reviewed files in `output/` folder

Once all checked, you have a working agent. Next phase: connect your real PostgreSQL using section "When You're Ready to Use YOUR PostgreSQL".
