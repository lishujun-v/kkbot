FROM python:3.12-slim
RUN pip install --no-cache-dir aiohttp==3.14.5
WORKDIR /app
COPY server.py .
USER 65534:65534
CMD ["python", "-B", "server.py"]
