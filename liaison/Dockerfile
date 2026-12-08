FROM python:3.13-slim
WORKDIR /app
COPY pyproject.toml ./
COPY relay_liaison ./relay_liaison
RUN pip install --no-cache-dir .
USER nobody
ENV PORT=8080
CMD ["python", "-m", "relay_liaison"]
