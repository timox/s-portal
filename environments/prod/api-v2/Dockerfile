# api-v2 — instance de traitement des demandes (agrégateur, cf AGENT-API-DESIGN D1).
FROM python:3.12-slim
WORKDIR /app
COPY api_v2.py /app/api_v2.py
EXPOSE 9100
HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
  CMD python3 -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:9100/api/vms/fleet/healthz').status==200 else 1)"
CMD ["python3", "/app/api_v2.py"]
