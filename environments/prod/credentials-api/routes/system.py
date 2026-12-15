#!/usr/bin/env python3
"""Routes systeme : health, documentation OpenAPI / Swagger UI."""

import os

from flask import Blueprint, jsonify

from responses import error_response
from config import VERSION

system_bp = Blueprint('system', __name__)


@system_bp.route('/health', methods=['GET'])
def health():
    """Health check (expose la version applicative)."""
    return jsonify({'status': 'ok', 'version': VERSION})


# ============================================
# DOCUMENTATION API (OpenAPI 3.1 + Swagger UI)
# ============================================

_OPENAPI_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'openapi.yaml')

_SWAGGER_UI_HTML = """<!DOCTYPE html>
<html lang="fr">
<head>
  <meta charset="UTF-8">
  <title>Pomeguac Credentials API — Documentation</title>
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <link rel="stylesheet" href="https://unpkg.com/swagger-ui-dist@5/swagger-ui.css">
  <style>body { margin: 0; }</style>
</head>
<body>
  <div id="swagger-ui"></div>
  <script src="https://unpkg.com/swagger-ui-dist@5/swagger-ui-bundle.js"></script>
  <script>
    window.onload = function () {
      window.ui = SwaggerUIBundle({
        url: 'openapi.yaml',
        dom_id: '#swagger-ui',
        deepLinking: true,
        showExtensions: true,
        showCommonExtensions: true,
        presets: [SwaggerUIBundle.presets.apis],
      });
    };
  </script>
</body>
</html>"""


@system_bp.route('/api/openapi.yaml', methods=['GET'])
def openapi_spec():
    """Sert la specification OpenAPI 3.1 (source de verite : openapi.yaml)."""
    try:
        with open(_OPENAPI_PATH, 'r', encoding='utf-8') as fh:
            return fh.read(), 200, {'Content-Type': 'application/yaml; charset=utf-8'}
    except FileNotFoundError:
        return error_response('Specification OpenAPI introuvable', 404)


@system_bp.route('/api/docs', methods=['GET'])
def api_docs():
    """Documentation interactive (Swagger UI) de l'API credentials."""
    return _SWAGGER_UI_HTML, 200, {'Content-Type': 'text/html; charset=utf-8'}
