FROM python:3.11-slim

# Image credentials-api : Flask + cryptography + psycopg pour gerer les
# credentials AD chiffres + la federation des bases Guacamole multi-sources.

WORKDIR /app

# Dependances systeme
# hadolint ignore=DL3008
RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

# Dependances Python
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Application : entrypoint mince app.py + modules d'infra + blueprints (routes/)
COPY app.py config.py log_filter.py crypto.py db.py guacamole.py auth.py roles.py responses.py ./
# credential_store : couche de stockage credential sur le modele v3
# (credential_account + binding + ownership), consommee par routes/*.
# openbao_store : coffre du secret (login+password) dans OpenBao KV v2, importe
# par credential_store. ABSENT -> ModuleNotFoundError 'openbao_store' au boot.
COPY credential_store.py openbao_store.py ./
# openbao_certs / openbao_pki : AppRoles dediees (page admin Certificats),
# importees par routes/certs.py. ABSENT -> ModuleNotFoundError au boot.
# cert_export : conversions DER/P7B/PFX (memes deux modules), aucun appel
# reseau, juste la lib cryptography deja en dependance.
COPY openbao_certs.py openbao_pki.py cert_export.py cert_inventory.py ./
# session_trace : journal append-only (JSONL) des evenements de cycle de vie des
# sessions, ecrit dans un repertoire hote monte en ecriture (cf docker-compose).
COPY session_trace.py haproxy_access.py ./
# guac_folders : helpers de dossiers TEMPLATES pour le clonage (sous-chemin,
# miroir sous le dossier utilisateur, controle qu'un modele ne porte pas d'identite).
# Importe par routes/connections.py. ABSENT -> ModuleNotFoundError au boot.
COPY guac_folders.py bastion_reaper.py guac_params.py guac_agent.py ./
COPY routes/ ./routes/
COPY rdweb.py .
# Specification OpenAPI servie par /api/openapi.yaml (Swagger UI sur /api/docs)
COPY openapi.yaml .

# User non-root
RUN useradd -m appuser && chown -R appuser:appuser /app
USER appuser

EXPOSE 5000

CMD ["gunicorn", "--bind", "0.0.0.0:5000", "--workers", "2", "app:app"]
