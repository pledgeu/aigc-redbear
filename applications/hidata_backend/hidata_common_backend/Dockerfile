FROM python:3.12-slim

ARG PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_INDEX_URL=${PIP_INDEX_URL} \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

RUN sed -i 's|http://deb.debian.org|https://mirrors.aliyun.com|g' \
        /etc/apt/sources.list.d/debian.sources \
    && apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

COPY applications/hidata_backend/shared/media/requirements.txt /tmp/shared/media/requirements.txt
COPY applications/hidata_backend/hidata_common_backend/requirements.txt /tmp/common/requirements.txt
RUN pip install --no-cache-dir --retries 12 --timeout 120 -r /tmp/common/requirements.txt

COPY applications /app/applications

EXPOSE 8001

CMD ["sh", "-c", "exec uvicorn applications.hidata_backend.hidata_common_backend.src.main:app --host 0.0.0.0 --port 8001 --workers ${BACKEND_WORKERS:-2}"]
