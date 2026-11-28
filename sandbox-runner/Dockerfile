FROM python:3.12-slim

WORKDIR /app
COPY pyproject.toml ./
RUN pip install --no-cache-dir fastapi "uvicorn[standard]"

COPY runner.py ./

# 生产运行建议：docker run --network none --read-only --memory 256m --cpus 0.5
EXPOSE 8100
CMD ["uvicorn", "runner:app", "--host", "0.0.0.0", "--port", "8100"]
