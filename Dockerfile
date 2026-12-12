FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd -m -u 10001 runner && mkdir /data && chown runner /data
ENV DATA_DIR=/data PYTHONDONTWRITEBYTECODE=1
COPY app.py submit_code.py .
COPY provider ./provider
USER runner
ENTRYPOINT ["python","app.py"]
CMD ["http"]
