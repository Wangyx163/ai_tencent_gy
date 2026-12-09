FROM python:3.12-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src \
    ZHUOWEI_HOST=0.0.0.0 \
    ZHUOWEI_PORT=7860 \
    ZHUOWEI_DISABLE_THINKING=1 \
    ZHUOWEI_ENABLE_VISION=0

COPY requirements.txt ./

RUN pip install --no-cache-dir --prefer-binary -i https://mirrors.aliyun.com/pypi/simple/ --trusted-host mirrors.aliyun.com -r requirements.txt

COPY src/ ./src/
COPY configs/ ./configs/
COPY skills/ ./skills/
COPY web/ ./web/
COPY zhuowei-demo/ ./zhuowei-demo/
COPY fixtures/ ./fixtures/
COPY docs/ ./docs/

RUN mkdir -p /app/var/storage /app/var/exports

EXPOSE 7860

CMD ["python", "-m", "zhuowei_workbench", "serve", "--host", "0.0.0.0", "--port", "7860"]
