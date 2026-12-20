# Gazettes

Sri Lanka Gazette.lk notices (Government Jobs, Courses, Private Jobs) – auto-updated hourly.

- `index.html` – the app (opens `notices.json`)
- `notices.json` – data, refreshed by GitHub Actions
- `scripts/fetch_notices.py` – reads gazette.lk (checks robots.txt first, never bypasses restrictions)
- `.github/workflows/update.yml` – runs the script every hour
