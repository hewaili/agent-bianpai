# 复用 embedding 服务的运行环境（已含 CPU torch / sentence-transformers），
# 避免重复下载数 GB 依赖。首次使用前先执行 docker compose up -d --build embedding。
FROM lingshu-embedding:3.1

WORKDIR /app
COPY app.py ./

ENV MODEL_PATH=/models/reranker
ENV HF_HUB_OFFLINE=1
ENV TRANSFORMERS_OFFLINE=1
EXPOSE 8091
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8091"]
