FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN --mount=type=secret,id=ca,target=/run/secrets/ca.pem if [ -f /run/secrets/ca.pem ]; then export PIP_CERT=/run/secrets/ca.pem; fi; pip install --no-cache-dir -r requirements.txt && mkdir /data && chown 10001 /data
COPY --chmod=644 bot.py .
USER 10001
ENV DATA=/data PYTHONUNBUFFERED=1
HEALTHCHECK --interval=30s CMD ["python","bot.py","health"]
CMD ["python","bot.py"]
