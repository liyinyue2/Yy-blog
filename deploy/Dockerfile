FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    ENV=production

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app/ ./app/
# 资源库数据源（/api/public/resources 读 content/resources.json，
# 不拷进来会静默返回空列表，见 docs/审计报告 §7-R1）
COPY content/ ./content/

# data/ uploads/ logs/ 由 volume 挂载，不打入镜像
EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "2"]
