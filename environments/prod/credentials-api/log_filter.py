#!/usr/bin/env python3
"""SECURITY: PASSWORD SCRUBBER (log protection).

Le scrubber precedent (override de logger.error sur les kwargs) etait
inoperant : tous les logs sensibles passent par des f-strings positionnelles
(`logger.error(f"... {e}")`), jamais par des kwargs. On le remplace par un
vrai logging.Filter applique au handler racine : il s'execute sur le MESSAGE
RENDU de chaque enregistrement (error ET warning ET info) et redige les
patterns `cle=valeur` / `"cle": "valeur"` sensibles.
"""

import re
import logging

_SENSITIVE_KEYS = ['password', 'passwd', 'pwd', 'secret', 'token', 'apikey',
                   'api_key', 'client_secret', 'db_pass', 'encryption_key']

# Capture `motcle<sep>valeur` ou <sep> = `=`, `:`, ` ` (apres `:` JSON), avec
# guillemets optionnels. Redige la valeur, garde la cle pour le diagnostic.
_SECRET_LOG_PATTERN = re.compile(
    r'(?i)\b(' + '|'.join(re.escape(k) for k in _SENSITIVE_KEYS) +
    r')(["\']?\s*[:=]\s*["\']?)([^\s"\',;}&]+)'
)


def _redact_secret_text(text):
    """Redige les valeurs sensibles dans une chaine de log deja rendue."""
    try:
        return _SECRET_LOG_PATTERN.sub(lambda m: m.group(1) + m.group(2) + '[REDACTED]', text)
    except Exception:
        return text


def _scrub_value(value):
    if isinstance(value, str) and value:
        return '[REDACTED]'
    return value


def _scrub_secrets(obj):
    """Redige recursivement un dict (utilitaire pour logguer un body de requete)."""
    if not isinstance(obj, dict):
        return obj
    result = {}
    for key, val in obj.items():
        if any(sensitive in key.lower() for sensitive in _SENSITIVE_KEYS):
            result[key] = _scrub_value(val)
        elif isinstance(val, dict):
            result[key] = _scrub_secrets(val)
        else:
            result[key] = val
    return result


class _SecretScrubFilter(logging.Filter):
    """Filtre de logging qui redige les secrets dans le message final.
    Applique sur le handler -> couvre error/warning/info, args positionnels
    inclus (le message est materialise via record.getMessage())."""
    def filter(self, record):
        try:
            rendered = record.getMessage()
            redacted = _redact_secret_text(rendered)
            if redacted != rendered:
                record.msg = redacted
                record.args = ()
        except Exception:
            pass
        return True


def install_log_scrubber():
    """Applique le filtre de redaction des secrets a tous les handlers racine."""
    for _h in logging.getLogger().handlers:
        _h.addFilter(_SecretScrubFilter())
