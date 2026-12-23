#!/bin/bash
# Script de synchronisation des admins Guacamole
# Mode 1: Liste d'utilisateurs en argument ou fichier (par défaut)
# Mode 2: Interrogation API Keycloak (--keycloak)
#
# Usage:
#   ./sync-guacamole-admins.sh user1 user2 user3
#   ./sync-guacamole-admins.sh --file admins.txt
#   ./sync-guacamole-admins.sh --keycloak

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"

# Charger variables d'environnement (gestion des caractères spéciaux)
if [ -f "$PROJECT_DIR/.env" ]; then
    while IFS='=' read -r key value; do
        # Ignorer commentaires et lignes vides
        [[ -z "$key" || "$key" =~ ^[[:space:]]*# ]] && continue
        # Supprimer espaces en début/fin de clé
        key=$(echo "$key" | xargs)
        # Exporter la variable (value peut contenir des caractères spéciaux)
        export "$key=$value"
    done < "$PROJECT_DIR/.env"
fi

# Configuration
DB_CONTAINER="guacamole-postgres"
DB_USER="guacamole_user"
DB_NAME="guacamole_db"
GUACADMIN_PASSWORD="${GUACAMOLE_ADMIN_PASSWORD:-}"

# Échappement SQL : double les apostrophes pour prévenir l'injection
sql_escape() {
    echo "${1//\'/\'\'}"
}

# Fonction pour exécuter une requête SQL
sql_exec() {
    echo "$1" | docker exec -i "$DB_CONTAINER" bash -c 'PGPASSWORD="$POSTGRES_PASSWORD" psql -U '"$DB_USER"' -d '"$DB_NAME"' -t'
}

# Fonction pour créer un utilisateur et lui donner les droits admin
grant_admin() {
    local raw_username="$1"
    [ -z "$raw_username" ] && return
    local username
    username="$(sql_escape "$raw_username")"

    # Vérifier si l'utilisateur existe
    USER_EXISTS=$(sql_exec "SELECT COUNT(*) FROM guacamole_entity WHERE name = '$username' AND type = 'USER';" | xargs)

    if [ "$USER_EXISTS" -eq 0 ]; then
        echo "  + $raw_username - Creation du compte"

        # Créer l'entité
        sql_exec "INSERT INTO guacamole_entity (name, type) VALUES ('$username', 'USER');" > /dev/null 2>&1

        # Créer l'utilisateur avec mot de passe impossible (auth SSO uniquement)
        sql_exec "
            INSERT INTO guacamole_user (entity_id, password_hash, password_salt, password_date)
            SELECT entity_id,
                decode('0000000000000000000000000000000000000000000000000000000000000000', 'hex'),
                decode('0000000000000000000000000000000000000000000000000000000000000000', 'hex'),
                CURRENT_TIMESTAMP
            FROM guacamole_entity WHERE name = '$username' AND type = 'USER';
        " > /dev/null 2>&1
    fi

    # Vérifier s'il a déjà les permissions admin
    HAS_ADMIN=$(sql_exec "
        SELECT COUNT(*) FROM guacamole_system_permission sp
        JOIN guacamole_entity e ON sp.entity_id = e.entity_id
        WHERE e.name = '$username' AND sp.permission = 'ADMINISTER';
    " | xargs)

    if [ "$HAS_ADMIN" -gt 0 ]; then
        echo "  = $raw_username - Deja admin"
        return
    fi

    # Attribuer les permissions système admin
    echo "  * $raw_username - Attribution permissions admin"
    sql_exec "
        INSERT INTO guacamole_system_permission (entity_id, permission)
        SELECT entity_id, permission::guacamole_system_permission_type
        FROM (
            VALUES
                ('$username', 'CREATE_CONNECTION'),
                ('$username', 'CREATE_CONNECTION_GROUP'),
                ('$username', 'CREATE_SHARING_PROFILE'),
                ('$username', 'CREATE_USER'),
                ('$username', 'CREATE_USER_GROUP'),
                ('$username', 'ADMINISTER')
        ) permissions (username, permission)
        JOIN guacamole_entity ON permissions.username = guacamole_entity.name
            AND guacamole_entity.type = 'USER'
        ON CONFLICT DO NOTHING;
    " > /dev/null 2>&1

    # Attribuer les permissions sur soi-même
    sql_exec "
        INSERT INTO guacamole_user_permission (entity_id, affected_user_id, permission)
        SELECT guacamole_entity.entity_id, guacamole_user.user_id, permission::guacamole_object_permission_type
        FROM (
            VALUES
                ('$username', '$username', 'READ'),
                ('$username', '$username', 'UPDATE'),
                ('$username', '$username', 'ADMINISTER')
        ) permissions (username, affected_username, permission)
        JOIN guacamole_entity          ON permissions.username = guacamole_entity.name AND guacamole_entity.type = 'USER'
        JOIN guacamole_entity affected ON permissions.affected_username = affected.name AND affected.type = 'USER'
        JOIN guacamole_user            ON guacamole_user.entity_id = affected.entity_id
        ON CONFLICT DO NOTHING;
    " > /dev/null 2>&1
}

# Fonction pour lister les admins actuels
list_admins() {
    echo "Admins Guacamole actuels:"
    sql_exec "
        SELECT e.name
        FROM guacamole_entity e
        JOIN guacamole_system_permission sp ON e.entity_id = sp.entity_id
        WHERE sp.permission = 'ADMINISTER' AND e.type = 'USER'
        ORDER BY e.name;
    " | grep -v '^$' | while read -r name; do
        echo "  - $name"
    done
}

# Fonction mode Keycloak (API Admin)
sync_from_keycloak() {
    local ADMIN_GROUP="${GUACAMOLE_ADMIN_GROUP:-example-admin-guacamole}"
    # Extraire l'URL de base Keycloak depuis KEYCLOAK_ISSUER (enlever /realms/xxx)
    local KEYCLOAK_BASE_URL="${KEYCLOAK_ISSUER%/realms/*}"

    echo "Mode Keycloak - Groupe: $ADMIN_GROUP"

    if [ -z "$KEYCLOAK_BASE_URL" ] || [ -z "$KEYCLOAK_ISSUER" ]; then
        echo "Erreur: KEYCLOAK_ISSUER non defini dans .env"
        exit 1
    fi

    # Obtenir token via l'issuer OIDC
    echo "Authentification Keycloak..."
    TOKEN_RESPONSE=$(curl -s -X POST \
        "${KEYCLOAK_ISSUER}/protocol/openid-connect/token" \
        -H "Content-Type: application/x-www-form-urlencoded" \
        -d "client_id=${OIDC_CLIENT_ID}" \
        -d "client_secret=${OIDC_CLIENT_SECRET}" \
        -d "grant_type=client_credentials")

    ACCESS_TOKEN=$(echo "$TOKEN_RESPONSE" | grep -o '"access_token":"[^"]*' | cut -d'"' -f4)

    if [ -z "$ACCESS_TOKEN" ]; then
        echo "Erreur: Impossible d'obtenir le token Keycloak"
        echo "Le client ${OIDC_CLIENT_ID} doit avoir:"
        echo "  - Service Account Enabled"
        echo "  - Role realm-management/view-users"
        echo "  - Role realm-management/query-groups"
        echo ""
        echo "Utilisez plutot le mode direct:"
        echo "  $0 username1 username2 ..."
        exit 1
    fi

    # Récupérer l'ID du groupe
    GROUP_ID=$(curl -s -X GET \
        "${KEYCLOAK_BASE_URL}/admin/realms/${KEYCLOAK_REALM}/groups?search=${ADMIN_GROUP}" \
        -H "Authorization: Bearer ${ACCESS_TOKEN}" \
        | grep -o '"id":"[^"]*"' | head -1 | cut -d'"' -f4)

    if [ -z "$GROUP_ID" ]; then
        echo "Erreur: Groupe $ADMIN_GROUP introuvable"
        exit 1
    fi

    # Récupérer les membres
    ADMIN_USERNAMES=$(curl -s -X GET \
        "${KEYCLOAK_BASE_URL}/admin/realms/${KEYCLOAK_REALM}/groups/${GROUP_ID}/members" \
        -H "Authorization: Bearer ${ACCESS_TOKEN}" \
        | grep -o '"username":"[^"]*"' | cut -d'"' -f4)

    if [ -z "$ADMIN_USERNAMES" ]; then
        echo "Aucun membre dans le groupe $ADMIN_GROUP"
        exit 0
    fi

    echo "$ADMIN_USERNAMES" | while read -r user; do
        [ -n "$user" ] && grant_admin "$user"
    done
}

# Changer mot de passe guacadmin si défini
update_guacadmin_password() {
    if [ -n "$GUACADMIN_PASSWORD" ]; then
        echo "Mise a jour mot de passe guacadmin..."

        SALT=$(openssl rand -hex 32 | tr '[:lower:]' '[:upper:]')
        # Passer le mot de passe via stdin pour eviter les problemes de caracteres speciaux
        HASH=$(printf '%s' "$GUACADMIN_PASSWORD" | python3 -c "
import hashlib, sys
password = sys.stdin.buffer.read()
salt = bytes.fromhex('$SALT')
hash_bytes = hashlib.sha256(password + salt).hexdigest().upper()
print(hash_bytes)
")

        sql_exec "
            UPDATE guacamole_user
            SET password_hash = decode('$HASH', 'hex'),
                password_salt = decode('$SALT', 'hex'),
                password_date = CURRENT_TIMESTAMP
            WHERE entity_id = (
                SELECT entity_id FROM guacamole_entity
                WHERE name = 'guacadmin' AND type = 'USER'
            );
        " > /dev/null 2>&1

        echo "  OK"
    fi
}

# === MAIN ===

echo "=== Synchronisation Admins Guacamole ==="
echo ""

# Vérifier connexion DB
if ! docker ps --format '{{.Names}}' | grep -q "^${DB_CONTAINER}$"; then
    echo "Erreur: Container $DB_CONTAINER non trouve"
    echo "Lancez d'abord: docker compose up -d"
    exit 1
fi

# Mettre à jour mot de passe guacadmin si défini
update_guacadmin_password

# Parser arguments
case "${1:-}" in
    --keycloak)
        sync_from_keycloak
        ;;
    --list)
        list_admins
        exit 0
        ;;
    --file)
        if [ -z "$2" ] || [ ! -f "$2" ]; then
            echo "Erreur: Fichier non specifie ou introuvable"
            echo "Usage: $0 --file admins.txt"
            exit 1
        fi
        echo "Lecture depuis $2..."
        while IFS= read -r username || [ -n "$username" ]; do
            username=$(echo "$username" | xargs)
            [ -n "$username" ] && [ "${username:0:1}" != "#" ] && grant_admin "$username"
        done < "$2"
        ;;
    --help|-h)
        echo "Usage:"
        echo "  $0 user1 user2 ...    Ajouter des admins directement"
        echo "  $0 --file admins.txt  Lire la liste depuis un fichier"
        echo "  $0 --keycloak         Synchroniser depuis groupe Keycloak"
        echo "  $0 --list             Lister les admins actuels"
        echo ""
        echo "Le username doit correspondre au X-Forwarded-Preferred-Username"
        echo "envoye par oauth2-proxy (generalement le username Keycloak/AD)"
        exit 0
        ;;
    "")
        echo "Usage: $0 <username> [username2] ..."
        echo "       $0 --help pour plus d'options"
        exit 1
        ;;
    *)
        # Mode direct avec usernames en arguments
        echo "Ajout des utilisateurs..."
        for username in "$@"; do
            grant_admin "$username"
        done
        ;;
esac

echo ""
list_admins
echo ""
echo "Termine."
