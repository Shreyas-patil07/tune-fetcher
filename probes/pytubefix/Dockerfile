FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates ffmpeg libatomic1 && rm -rf /var/lib/apt/lists/*
RUN python -m pip install pytubefix==11.5.0
WORKDIR /app
COPY probe.py .
RUN useradd --system --uid 10001 --create-home probe
USER probe
EXPOSE 10000
CMD ["python", "probe.py"]
