FROM python:3.13-slim

WORKDIR /app

COPY pyproject.toml uv.lock ./
RUN pip install --no-cache-dir uv && uv sync --frozen --no-dev

COPY buildinglink.py .

ENTRYPOINT ["uv", "run", "python", "buildinglink.py"]
CMD ["--mqtt", "--interval", "900"]
