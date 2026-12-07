# Railway: one service serves the API and the pages (backend/serve.py). Only backend/app and the served frontend folders are copied.
FROM python:3.13-slim
WORKDIR /srv
COPY backend/requirements.txt backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt
COPY backend/app backend/app
COPY backend/serve.py backend/run_local.py backend/run_live_tests.py backend/
COPY frontend/pages frontend/pages
COPY frontend/css frontend/css
COPY frontend/js frontend/js
COPY frontend/assets frontend/assets
WORKDIR /srv/backend
CMD ["python", "serve.py"]
