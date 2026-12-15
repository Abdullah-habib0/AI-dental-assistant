FROM python:3.14-slim
ENV VOICE_HOSTED=1 PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 ca-certificates \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt
RUN useradd --create-home --user-group --uid 10001 dentalworker
USER dentalworker
COPY agent.py backend_client.py speech_http.py main.py ./
RUN python -m livekit.agents download-files
CMD ["python", "-m", "livekit.agents", "start", "main.py"]
