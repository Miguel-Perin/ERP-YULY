# ERP-YULY agent instructions

## Project layout

- The application is in `yuly_erp/`.
- `yuly_erp/app.py` is the Flask application and contains route handlers, SQLite schema initialization, migrations, and inline Jinja views.
- `yuly_erp/wsgi.py` initializes the database and demo data for Gunicorn.
- `yuly_erp/verificar_demo.py` is the integration and concurrency verification script.
- Deployment and local setup are documented in `yuly_erp/README.md`.
- Do not treat the root `README.md` as application documentation; it only identifies the repository.

## Technology and execution

- Use Python 3.12 with the dependencies in `yuly_erp/requirements.txt`.
- Run application commands from `yuly_erp/` unless the task explicitly requires another working directory.
- For local development, require `SECRET_KEY` and `ERP_ADMIN_PASSWORD`, set `ERP_DB` to an isolated demo database, and set `ERP_COOKIE_SECURE=0` only for local HTTP.
- Run the application with `python app.py`.
- Run the demo verification with `python verificar_demo.py`.
- Deployment uses one Gunicorn worker and persistent SQLite storage. Keep SQLite single-instance assumptions intact.

## Code conventions

- Preserve the application's concise, mostly monolithic Flask style. Add routes and helpers to `app.py` unless a change genuinely warrants a different module.
- Keep routes, database access, form parsing, validation, and Jinja responses in the existing local patterns.
- Keep user-facing text in Brazilian Portuguese.
- Store monetary values as integer cents. Use `cents()` and `fmt()`/the `brl` Jinja filter for parsing and formatting.
- Use `sqlite3.Row`, parameterized SQL, `BEGIN IMMEDIATE` for state-changing transactions that need serialization, and `with db()` transaction patterns.
- Perform schema changes compatibly with existing databases through `init()` and `ALTER TABLE` checks rather than destructive migrations.
- Preserve the demo-only guard and never remove `ERP_DEMO=1` restrictions or weaken authentication/cookie settings.

## Database and financial invariants

- Preserve one sale per piece: a piece may be sold only once and must transition through `disponivel -> vendida`.
- Use transactions and explicit piece availability checks to prevent concurrent duplicate sales.
- Preserve historical values on `sale_items`: commission rate, extra amount, payout base, and amount due must remain snapshots of the sale-time contract.
- Receipts may not exceed the sale balance. Partial receipts must reduce installments and update `sales.received_cents`.
- Payouts are allowed only after full receipt and must not be duplicated or exceed the recorded supplier amount due.
- Sale, receipt, payout, and deletion flows must maintain SQLite foreign keys and pass `PRAGMA foreign_key_check`.
- Keep backup output free of authentication secrets and login-attempt records.

## Security and form handling

- Protect all state-changing POST routes with the existing session CSRF mechanism.
- Keep the `@auth` decorator on administrative routes.
- Validate dates, IDs, cents, statuses, and allow-listed categories before database writes.
- Use `hmac.compare_digest` for secrets and `check_password_hash`/`generate_password_hash` for credentials.
- Do not commit `.env`, SQLite files, CSV data, credentials, backups, or virtual environments.
- Keep security headers and secure cookie defaults intact; HTTPS is required outside local development.

## Verification

- Add or update focused assertions in `yuly_erp/verificar_demo.py` for behavior changes, especially sales, receipts, payouts, CSRF, authentication, backups, and concurrent operations.
- After application changes, run `cd yuly_erp && python verificar_demo.py`.
- The script creates temporary databases and sessions, so it must remain independent of real data and credentials.
- For deployment-only changes, review `Dockerfile`, `render.yaml`, environment variables, health check behavior, and persistent `/var/data` or `/data` storage.
