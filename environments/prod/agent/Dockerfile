# agent — agent générique pomeguac (capabilities host / haproxy / bastion). Cf AGENT-SPEC.
# Image minimale ; tourne en root pour lire le socket Runtime (mode 660, uid 99).

# CLI Docker (client seul, pas de daemon). Necessaire a la capability `bastion` :
# bastion-agent.sh cree/detruit des conteneurs ephemeres via la CLI. L'agent lui-meme
# lit le socket en HTTP (docker_api) et n'en a pas besoin, mais le script si.
# Sans ce binaire, un agent conteneurise ne peut PAS lancer de bastion — c'est ce qui
# obligeait a le faire tourner en systemd sur l'hote.
FROM docker:27-cli AS dockercli

FROM python:3.12-slim
WORKDIR /app
COPY --from=dockercli /usr/local/bin/docker /usr/local/bin/docker
# dnsutils (dig) : capability `dns`, requetes au resolveur interne (le DNS public
# se verifie par DNS sur HTTPS, le firewall detournant le port 53 sortant).
RUN apt-get update \
    && apt-get install -y --no-install-recommends dnsutils \
    && rm -rf /var/lib/apt/lists/*
COPY agent.py /app/agent.py
COPY dns_check.py /app/dns_check.py
EXPOSE 9099
# Healthcheck = /healthz (public, S1)
HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
  CMD python3 -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:9099/api/applications/haproxy/api/healthz').status==200 else 1)"
CMD ["python3", "/app/agent.py"]
