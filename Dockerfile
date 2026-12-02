# Website image for Render (free) + Neon Postgres (free). No Microsoft ODBC driver needed.
# (The old SQL Server / Azure image is kept as Dockerfile.azure)
FROM python:3.12-slim-bookworm
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    WARM_ON_IMPORT=1 BEHIND_PROXY=1 HTTPS=1 MPLBACKEND=Agg
WORKDIR /srv
COPY requirements-web.txt .
RUN pip install --no-cache-dir -r requirements-web.txt
COPY app ./app
COPY src ./src
COPY reports ./reports
ENV DATA_SOURCE=sql
EXPOSE 8000
# one worker + threads: the data cache and the background AI summary live in the process memory
CMD ["sh", "-c", "gunicorn --chdir app --workers 1 --threads 4 --timeout 120 --bind 0.0.0.0:${PORT:-8000} app:app"]
