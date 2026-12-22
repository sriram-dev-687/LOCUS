FROM ghcr.io/astral-sh/uv:0.7.18 AS uv
FROM python:3.11-slim
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-cache && .venv/bin/python -c 'import en_core_web_sm; en_core_web_sm.load()' && useradd --uid 10001 --create-home agent && mkdir out && chown agent out
ENV PATH="/app/.venv/bin:$PATH" PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 TMPDIR=/tmp
COPY . .
USER agent
ENTRYPOINT ["python","-m","core.cli"]
CMD ["serve"]
