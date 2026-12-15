"""Verdict antivirus de Fichiers : décision de l'amont, plus deux règles du portail.

Déposé par le rôle pomeguac_drive dans les conteneurs drive-backend et
drive-worker (/app, donc importable), et désigné par callback_path dans
MALWARE_DETECTION_PARAMETERS.

1. Un fichier trop gros pour être analysé est refusé. L'amont le laisse
   télécharger (FILE_TOO_LARGE_TO_ANALYZE) ; ici il est traité comme suspect.
2. Chaque verdict est inscrit dans filetransfer_scan_log, la table des
   autres scanners (drive Guacamole, Filestash), lue par la vue « Transfert
   sécurisé » du portail. Vocabulaire repris de scan-airlock.sh.

Un échec d'écriture du journal ne change pas le verdict, mais il est
journalisé en erreur : jamais silencieux.
"""

import logging
import os

import psycopg
from lasuite.malware_detection.enums import ReportStatus

from core.malware_detection import malware_detection_callback
from core.models import Item, ItemUploadStateChoices

logger = logging.getLogger("drive.security")

ZONE = "fichiers"
TOO_LARGE = 413


def callback(file_path, status, error_info, **kwargs):
    """Apply the portal rules, then the upstream callback, then log the verdict."""
    too_large = status == ReportStatus.UNKNOWN and error_info.get("error_code") == TOO_LARGE
    malware_detection_callback(
        file_path, ReportStatus.UNSAFE if too_large else status, error_info, **kwargs
    )
    try:
        item = Item.objects.select_related("creator").get(pk=kwargs.get("item_id"))
    except Item.DoesNotExist:
        return
    _log(item, *_verdict(status, too_large, item, error_info))


def _verdict(status, too_large, item, error_info):
    if too_large:
        return "ERROR", "refused", error_info.get("error")
    if status == ReportStatus.SAFE:
        return "CLEAN", "available", None
    if status == ReportStatus.UNSAFE:
        return "INFECTED", "quarantined", error_info.get("error")
    # Analyse impossible : l'amont bloque le fichier, sauf s'il était déjà prêt.
    action = "available" if item.upload_state == ItemUploadStateChoices.READY else "held"
    return "ERROR", action, error_info.get("error")


def _log(item, verdict, action, threat):
    creator = item.creator
    username = (creator.email or creator.sub) if creator else ""
    try:
        with psycopg.connect(
            host=os.environ["SCAN_LOG_DB_HOST"],
            port=os.environ["SCAN_LOG_DB_PORT"],
            dbname=os.environ["SCAN_LOG_DB_NAME"],
            user=os.environ["SCAN_LOG_DB_USER"],
            password=os.environ["SCAN_LOG_DB_PASSWORD"],
            connect_timeout=10,
        ) as conn:
            conn.execute(
                "INSERT INTO filetransfer_scan_log"
                " (zone, username, file_name, size_bytes, verdict, action, threat)"
                " VALUES (%s, %s, %s, %s, %s, %s, %s)",
                (ZONE, username[:128], item.title, item.size or 0, verdict, action, threat),
            )
    except Exception:  # noqa: BLE001 - the verdict stands, the failure is logged
        logger.exception("Scan log write failed for item %s (%s %s)", item.pk, verdict, action)
