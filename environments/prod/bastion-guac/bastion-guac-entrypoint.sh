#!/bin/bash
# Script de configuration dynamique Guacamole Bastion Éphémère
# Stack LEAN : json-auth UNIQUEMENT, PAS de PostgreSQL, PAS de schéma JDBC
# Auth = tokens JSON signés par credentials-api (cœur .85)

set -euo pipefail

echo "🚀 Configuration Guacamole Bastion (/ephnav)"

# Import certificat CA dans le truststore Java (pour OIDC HTTPS)
CA_CERT_FILE="/certs/ca.crt"
if [ -f "$CA_CERT_FILE" ]; then
    echo "🔐 Import certificat CA dans truststore Java..."
    # Trouver le truststore Java
    JAVA_HOME=${JAVA_HOME:-$(dirname $(dirname $(readlink -f $(which java))))}
    TRUSTSTORE="$JAVA_HOME/lib/security/cacerts"
    if [ -f "$TRUSTSTORE" ]; then
        # Supprimer l'ancien certificat s'il existe
        keytool -delete -alias bastion-ca -keystore "$TRUSTSTORE" -storepass changeit 2>/dev/null || true
        # Importer le nouveau
        keytool -import -trustcacerts -alias bastion-ca -file "$CA_CERT_FILE" -keystore "$TRUSTSTORE" -storepass changeit -noprompt
        echo "✅ Certificat CA importé"
    else
        echo "⚠️  Truststore Java non trouvé: $TRUSTSTORE"
    fi
else
    echo "⚠️  Certificat CA non trouvé: $CA_CERT_FILE (OIDC HTTPS peut échouer)"
fi

# Synchronisation des extensions nécessaires (json-auth inclus dans l'image)
TARGET_EXT_DIR="${GUACAMOLE_HOME}/extensions"
DEFAULT_EXT_DIR="${GUACAMOLE_HOME}/defaults/extensions"
EXTRA_EXT_DIR="${GUACAMOLE_HOME}/extensions-extra"

mkdir -p "${TARGET_EXT_DIR}" "${GUACAMOLE_HOME}/lib"

sync_extension_dir() {
    local source_dir="$1"
    local label="$2"

    if [ ! -d "$source_dir" ]; then
        return
    fi

    shopt -s nullglob
    for jar in "$source_dir"/*.jar; do
        local dest="${TARGET_EXT_DIR}/$(basename "${jar}")"
        if [ ! -f "$dest" ] || ! cmp -s "$jar" "$dest"; then
            cp -f "$jar" "$dest"
            echo "   → Extension ${label}: $(basename "$jar") copiée"
        fi
    done
    shopt -u nullglob
}

echo "📦 Synchronisation des extensions..."
sync_extension_dir "$DEFAULT_EXT_DIR" "de base"
sync_extension_dir "$EXTRA_EXT_DIR" "supplémentaire"

# Vérifier que json-auth est présent
if ! ls "${TARGET_EXT_DIR}"/guacamole-auth-json-*.jar >/dev/null 2>&1; then
    echo "❌ ERREUR: Extension json-auth non trouvée dans ${TARGET_EXT_DIR}"
    echo "          Bastion requiert guacamole-auth-json-*.jar"
    ls -la "${TARGET_EXT_DIR}" 2>/dev/null || true
    exit 1
fi
echo "✅ Extension json-auth détectée"

# Bastion = json-auth SEULEMENT. On PURGE toute autre extension : chargée SANS sa
# config, l'extension openid (et jdbc) leve une erreur qui HALT le processus d'auth
# ("Property openid-authorization-endpoint is required") -> json-auth ne s'execute
# jamais -> "la connexion demandee n'existe pas". On garde guacamole-auth-json et
# les extensions posees VOLONTAIREMENT dans extensions-extra par Ansible (ex :
# guacamole-filetransfer.jar, role pomeguac_bastion_guac) ; la purge ne vise que
# les extensions de base de l'image (openid, jdbc...).
shopt -s nullglob
for jar in "${TARGET_EXT_DIR}"/*.jar; do
    name="$(basename "$jar")"
    case "$name" in
        guacamole-auth-json-*.jar) : ;;  # garder
        *)
            if [ -f "${EXTRA_EXT_DIR}/${name}" ]; then
                echo "   ✓ garde ${name} (extensions-extra)"
            else
                echo "   ✂ retrait ${name} (extension de base hors json-auth)"; rm -f "$jar"
            fi
            ;;
    esac
done
shopt -u nullglob

# guacamole.properties est RENDU par le rôle Ansible (source = inventaire,
# pomeguac_json_secret_key) et monté READ-ONLY. On NE le régénère PAS ici : écrire
# sur un mount ro planterait le conteneur (set -e). On vérifie juste sa présence
# et la clé json-auth.
GUACAMOLE_CONTEXT="${GUACAMOLE_CONTEXT:-ephnav}"
PROPS="${GUACAMOLE_HOME}/guacamole.properties"
if [ ! -f "$PROPS" ]; then
    echo "❌ ERREUR: guacamole.properties absent ($PROPS) — attendu rendu par le rôle"
    exit 1
fi
if ! grep -q '^json-secret-key:' "$PROPS"; then
    echo "❌ ERREUR: json-secret-key absent de guacamole.properties (json-auth cassé)"
    exit 1
fi
echo "✅ guacamole.properties présent (json-auth)"

# ===== RENOMMAGE DU CONTEXTE GUACAMOLE VERS /ephnav =====
# Tomcat (unpackWARs=true autoDeploy=true) dérive le contexte du NOM du webapp :
#   guacamole.war | webapps/guacamole/  → /guacamole
#   ephnav.war    | webapps/ephnav/     → /ephnav
# On RENOMME (mv, pas cp) pour n'exposer QUE /ephnav, et on gère les DEUX layouts
# possibles de l'image (war non explosé OU dossier déjà explosé).
echo "🔄 Préparation du contexte /${GUACAMOLE_CONTEXT}..."

WEBAPPS="${CATALINA_HOME}/webapps"
GUAC_WAR="${WEBAPPS}/guacamole.war"
CTX_WAR="${WEBAPPS}/${GUACAMOLE_CONTEXT}.war"

if [ -f "$GUAC_WAR" ] && [ ! -f "$CTX_WAR" ] && [ ! -d "${WEBAPPS}/${GUACAMOLE_CONTEXT}" ]; then
    mv "$GUAC_WAR" "$CTX_WAR"
    echo "✅ WAR renommé : guacamole.war → ${GUACAMOLE_CONTEXT}.war"
elif [ -d "${WEBAPPS}/guacamole" ] && [ ! -d "${WEBAPPS}/${GUACAMOLE_CONTEXT}" ]; then
    mv "${WEBAPPS}/guacamole" "${WEBAPPS}/${GUACAMOLE_CONTEXT}"
    echo "✅ Webapp renommé : guacamole/ → ${GUACAMOLE_CONTEXT}/"
fi
# Nettoyer tout reliquat /guacamole (évite un double contexte exposé).
rm -f "$GUAC_WAR"
rm -rf "${WEBAPPS}/guacamole"
if [ ! -f "$CTX_WAR" ] && [ ! -d "${WEBAPPS}/${GUACAMOLE_CONTEXT}" ]; then
    echo "❌ ERREUR: webapp Guacamole introuvable (ni guacamole.war ni webapps/guacamole)"
    ls -la "$WEBAPPS" 2>/dev/null || true
    exit 1
fi

# Vérification configuration
echo ""
echo "📋 Configuration finale:"
echo "   - Contexte : /$GUACAMOLE_CONTEXT"
echo "   - Guacd : ${GUACD_HOSTNAME}:${GUACD_PORT}"
echo "   - Auth : json-auth (tokens signés)"
echo "   - Endpoint API : http://localhost:8080/$GUACAMOLE_CONTEXT/api/tokens"
echo ""

echo "🚀 Démarrage Tomcat..."
exec "$@"
