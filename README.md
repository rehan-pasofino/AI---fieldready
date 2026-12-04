# FieldReady

Multi-tenant AI operations SaaS for construction contractors (FastAPI, Vue 3, PostgreSQL).

## Tech stack

fastapi, httpx, lxml, SQLAlchemy

## Layout

- `.env.example`
- `AICG Branding/`
- `CLAUDE.md`
- `PROJECT_STATE.md`
- `WCR/`
- `backend/`
- `deploy/`
- `directives/`
- `docs/`
- `execution/`
- `fieldready_claude_code_instructions.md`
- `fieldready_design_tokens.md`
- `fieldready_spec.md`
- `frontend/`
- `marketing/`
- `sop_sources/`

## Setup

```bash
pip install -r requirements.txt
cp .env.example .env   # add your own credentials
```

## Notes

Scraped data, spreadsheets, credentials and run output are intentionally not included. Client, site-account and spreadsheet identifiers were replaced with placeholders; supply your own through environment variables.
