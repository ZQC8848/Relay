FROM python:3.13-slim
# git: the Liaison reads the team repository to check what really landed. The clone is
# mounted from outside and owned by another user, hence safe.directory.
RUN apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/* \
    && git config --system --add safe.directory '*'
WORKDIR /app
COPY pyproject.toml ./
COPY relay_liaison ./relay_liaison
RUN pip install --no-cache-dir .
USER nobody
ENV PORT=8080
CMD ["python", "-m", "relay_liaison"]
