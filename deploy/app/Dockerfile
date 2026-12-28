FROM python:3.12-slim
ARG PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHON_DOTENV_DISABLED=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
WORKDIR /app
COPY applications/hidata_backend/shared/media/requirements.txt applications/hidata_backend/shared/media/
COPY applications/hidata_backend/hidata_common_backend/requirements.txt applications/hidata_backend/hidata_common_backend/
COPY applications/hidata_backend/hidata_canvas_backend/requirements.txt applications/hidata_backend/hidata_canvas_backend/
COPY applications/hidata_backend/hidata_manage_backend/requirements.txt applications/hidata_backend/hidata_manage_backend/
COPY applications/hidata_aiend/requirements.txt applications/hidata_aiend/
RUN python -m pip install --no-cache-dir --retries 3 --timeout 60 \
      -r applications/hidata_backend/hidata_common_backend/requirements.txt \
      -r applications/hidata_backend/hidata_canvas_backend/requirements.txt \
      -r applications/hidata_backend/hidata_manage_backend/requirements.txt \
      -r applications/hidata_aiend/requirements.txt && python -m pip check
RUN sed -i 's|http://deb.debian.org|https://mirrors.aliyun.com|g' /etc/apt/sources.list.d/debian.sources && \
    apt-get update && apt-get install -y --no-install-recommends ffmpeg fonts-wqy-zenhei && \
    rm -rf /var/lib/apt/lists/*
USER 10001:10001
