# Python 3.14 = the version the tests and the hashed lock file (backend/requirements.txt, from requirements.in) use.
# Railway: one service serves the API and the pages (backend/serve.py). Only backend/app and the served frontend folders are copied.
FROM python:3.15-slim
WORKDIR /srv
COPY backend/requirements.txt backend/requirements.txt
RUN pip install --no-cache-dir --require-hashes -r backend/requirements.txt
COPY backend/app backend/app
COPY backend/serve.py backend/run_local.py backend/run_calendar.py backend/run_reminders.py backend/run_purge.py backend/
COPY frontend/pages frontend/pages
COPY frontend/css frontend/css
COPY frontend/js frontend/js
COPY frontend/assets frontend/assets
COPY frontend/sw.js frontend/manifest.webmanifest frontend/
WORKDIR /srv/backend
CMD ["python", "serve.py"]
