FROM python:3.11-slim-bookworm

RUN apt-get update \
    && apt-get install -y --no-install-recommends git curl ca-certificates p7zip-full \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY . /app
RUN bash render-build.sh

ENV PYTHONUNBUFFERED=1
ENV MACOS_ADI_BINARY=/app/bin/CoreADI.x86_64
ENV FINDMY_DAYS=7
EXPOSE 10000
CMD ["python", "server.py"]
