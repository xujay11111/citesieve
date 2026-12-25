FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY pyproject.toml README.md LICENSE NOTICE ./
COPY src ./src

RUN python -m pip install --upgrade pip \
    && python -m pip install ".[web]" \
    && useradd --create-home --shell /bin/sh citesieve \
    && mkdir -p /home/citesieve/.cache/citesieve \
    && chown -R citesieve:citesieve /home/citesieve

USER citesieve

EXPOSE 8765

ENTRYPOINT ["citesieve"]
CMD ["serve", "--host", "0.0.0.0", "--port", "8765"]
