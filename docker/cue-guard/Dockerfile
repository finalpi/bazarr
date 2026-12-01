FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
RUN pip install --no-cache-dir numpy==2.2.6 onnxruntime==1.23.2 tokenizers==0.22.1
COPY fetch_model.py service.py ./
RUN python fetch_model.py
USER 65534:65534
EXPOSE 8088
HEALTHCHECK --interval=20s --timeout=4s --start-period=15s CMD ["python", "-c", "from urllib.request import urlopen; urlopen('http://127.0.0.1:8088/health', timeout=3).close()"]
CMD ["python", "service.py"]
