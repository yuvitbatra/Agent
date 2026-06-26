# Jarvis Slack bot. The agent spawns MCP servers as subprocesses via `npx` (Node)
# and `uvx` (uv), so the image needs both runtimes plus Playwright's Chromium.
FROM python:3.14-slim

# uv (provides `uv` and `uvx`)
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

# Node.js 20 (provides `npx`) + minimal tooling
RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates \
    && curl -fsSL https://deb.nodesource.com/setup_20.x | bash - \
    && apt-get install -y --no-install-recommends nodejs \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Install Python deps first for layer caching
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev

# Chromium for the Playwright browser MCP (downloads system deps too)
RUN npx -y playwright install --with-deps chromium

COPY . .

# Socket Mode bot — no inbound ports needed.
CMD ["uv", "run", "python", "slack_app.py"]
