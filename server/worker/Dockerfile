FROM python:3.12-slim
# Worker runs the same codebase as the API (engine, connectors,
# planner) so the queue consumer and the API can never drift apart.
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app
COPY server/api/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY server/api/ .
COPY server/worker/main.py /app/worker_main.py

# 非 root 运行（与 API 镜像一致）
RUN useradd --create-home --uid 10001 lumen \
    && chown -R lumen:lumen /app
USER lumen

CMD ["python", "worker_main.py"]
