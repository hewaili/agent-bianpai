FROM python:3.12-slim

WORKDIR /app
COPY pyproject.toml ./
# 只安装 CPU 版 torch，避免把 CUDA 依赖（数 GB）打进镜像
RUN pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu \
    && pip install --no-cache-dir fastapi "uvicorn[standard]" sentence-transformers numpy

COPY app.py ./

ENV MODEL_PATH=/models/bge
ENV HF_HUB_OFFLINE=1
ENV TRANSFORMERS_OFFLINE=1
EXPOSE 8090
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8090"]
