FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1
WORKDIR /srv

# Dependencies change rarely and code often. Installing them first lets Docker
# reuse this slow step. The lock file gives every build the same versions.
COPY requirements.lock .
RUN pip install --no-cache-dir -r requirements.lock

COPY app app
COPY db db
COPY knowledge knowledge

# If someone breaks into the app, they are not root inside the container.
USER nobody

CMD ["uvicorn", "app.api:app", "--host", "0.0.0.0", "--port", "8000"]
