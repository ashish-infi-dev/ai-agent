# Agentic Database Tuner & SQL Performance Optimizer

An autonomous agent that monitors PostgreSQL slow queries, analyzes execution plans, proposes index optimizations, tests them in a sandbox database, and generates migration files with before/after performance charts.

```
Monitor → Inspect → Reason → Experiment → Deliver
```

## What It Does

| Step | Action |
|------|--------|
| **Monitor** | Detects queries >500ms via `pg_stat_statements` |
| **Inspect** | Runs `EXPLAIN ANALYZE`, parses plans, loads schema |
| **Reason** | Proposes indexes (rule-based + optional LLM) |
| **Experiment** | Tests proposals in isolated sandbox DB |
| **Deliver** | Outputs SQL migration, markdown report, chart, PR template |

## Quick Start

### Prerequisites (you need these)

- [Docker Desktop](https://www.docker.com/products/docker-desktop/) (running)
- Python 3.11+
- Git (optional, for PR workflow later)

### Step 1: Start databases

```bash
docker compose up -d
```

Wait ~30 seconds for Postgres to initialize and seed 750k demo rows.

### Step 2: Install Python dependencies

```bash
python -m venv .venv

# Windows
.venv\Scripts\activate

# macOS/Linux
source .venv/bin/activate

pip install -r requirements.txt
```

### Step 3: Configure environment

```bash
copy .env.example .env     # Windows
cp .env.example .env       # macOS/Linux
```

Edit `.env` only if you use a different Postgres host or want LLM reasoning.

### Step 4: Run the agent

```bash
python main.py run
```

Output appears in `./output/`:
- `migrations/` — SQL files with forward + rollback
- `reports/` — detailed analysis
- `charts/` — before/after bar charts
- `prs/` — GitHub PR description templates

## CLI Commands

```bash
python main.py status          # Show config
python main.py monitor         # List slow queries only
python main.py explain "SQL"   # EXPLAIN ANALYZE one query
python main.py schema          # Show demo table schema
python main.py run             # Full agent pipeline
python main.py run --limit 5   # Process up to 5 slow queries
```

## Project Structure

```
├── docker-compose.yml      # Main + sandbox Postgres
├── main.py                 # CLI entry point
├── scripts/
│   ├── init-main.sql       # Schema + pg_stat_statements
│   ├── init-sandbox.sql    # Sandbox schema (mirrors main)
│   └── seed_demo_data.sql  # 50k users, 200k orders, 500k items
├── tuner/
│   ├── monitor.py          # pg_stat_statements collector
│   ├── inspect.py          # EXPLAIN + schema crawler
│   ├── reason.py           # Index proposal engine
│   ├── experiment.py       # Sandbox testing + benchmarks
│   ├── deliver.py          # Migrations, reports, charts
│   └── agent.py            # Orchestrator
└── output/                 # Generated artifacts (gitignored)
```

## Using Your Own PostgreSQL

To point at your real database instead of Docker demo:

1. Update `.env`:
   ```
   DATABASE_URL=postgresql://user:pass@your-host:5432/your_db
   SANDBOX_DATABASE_URL=postgresql://user:pass@localhost:15433/saas_sandbox
   ```

2. On your DB, enable monitoring:
   ```sql
   CREATE EXTENSION IF NOT EXISTS pg_stat_statements;
   ```

3. Grant read access to the tuner user:
   ```sql
   CREATE USER tuner_readonly WITH PASSWORD 'your_password';
   GRANT CONNECT ON DATABASE your_db TO tuner_readonly;
   GRANT USAGE ON SCHEMA public TO tuner_readonly;
   GRANT SELECT ON ALL TABLES IN SCHEMA public TO tuner_readonly;
   ```

4. Keep sandbox on Docker (recommended) — experiments never touch production.

## Optional: LLM-Powered Reasoning

Add to `.env`:
```
OPENAI_API_KEY=sk-...
OPENAI_MODEL=gpt-4o-mini
```

Without an API key, the agent uses rule-based analysis (works well for missing indexes).

## Demo Slow Queries

The seed data intentionally omits indexes on:
- `orders.user_id` — causes seq scan on user order lookups
- `orders.status` — causes seq scan on status filters
- `order_items.order_id` — slows joins

## Safety

- Production DB is **read-only** (EXPLAIN ANALYZE only)
- All writes (indexes) happen in **sandbox only**
- Migrations use `CREATE INDEX CONCURRENTLY` for production rollout
- Human review required before applying migrations

## Roadmap

- [ ] GitHub PR automation (`gh pr create`)
- [ ] Prisma migration output
- [ ] AWS RDS / CloudWatch cost ROI
- [ ] Scheduled monitoring (cron/Temporal)
- [ ] Query rewrite suggestions (subquery → join)
