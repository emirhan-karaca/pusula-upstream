FROM ghcr.io/astral-sh/uv:0.11.21 AS uv
FROM python:3.11-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 UV_NO_CACHE=1 \
    UV_PYTHON_DOWNLOADS=never PATH="/app/.venv/bin:$PATH"
WORKDIR /app
COPY --from=uv /uv /bin/uv
RUN apt-get update && apt-get install --no-install-recommends -y libgl1 libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --system pusula && useradd --system --gid pusula --no-create-home pusula
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project
COPY alembic.ini ./
COPY migrations migrations
COPY app app
USER pusula
EXPOSE 8200
ENTRYPOINT ["python", "-m", "app.industrial.container_runtime"]
CMD ["serve"]
