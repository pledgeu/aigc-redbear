FROM python:3.12-slim

ARG PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_INDEX_URL=${PIP_INDEX_URL} \
    PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app

COPY hidata_manage_backend/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir --retries 12 --timeout 120 -r /tmp/requirements.txt

COPY hidata_backend /app/hidata_backend
COPY hidata_manage_backend /app/hidata_manage_backend

EXPOSE 8005
CMD ["uvicorn", "hidata_manage_backend.src.main:app", "--host", "0.0.0.0", "--port", "8005"]
