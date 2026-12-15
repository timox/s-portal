#!/bin/bash
# =============================================================================
# GESTION DES CONNEXIONS GUACAMOLE VIA POSTGRESQL
# =============================================================================
# Usage:
#   ./manage-connections.sh list                    - Lister les connexions
#   ./manage-connections.sh show <id>               - Voir les paramètres
#   ./manage-connections.sh create-rdp <name> <host> [user] [pass]
#   ./manage-connections.sh enable-drive <id>       - Activer drive isolation
#   ./manage-connections.sh set-param <id> <name> <value>
#   ./manage-connections.sh delete <id>             - Supprimer connexion
#   ./manage-connections.sh users                   - Lister les utilisateurs
#   ./manage-connections.sh grant <conn_id> <user>  - Accorder accès
# =============================================================================

set -e

# Mode container local (default) : docker exec guacamole-postgres ...
# Mode reseau : si GUAC_DB_HOST est defini (ex: 10.0.1.86), tape en TCP
# depuis un client psql dockerise (pas besoin de psql installe sur l'hote).
# Exemples :
#   Sur la VM Guacamole :     ./manage-connections.sh list
#   Depuis une autre VM :     GUAC_DB_HOST=10.0.1.86 GUAC_DB_PASS=xxx \
#                               ./manage-connections.sh list
DB_CONTAINER="${GUAC_DB_CONTAINER:-guacamole-postgres}"
DB_USER="${GUAC_DB_USER:-guacamole_user}"
DB_NAME="${GUAC_DB_NAME:-guacamole_db}"
DB_HOST="${GUAC_DB_HOST:-}"
DB_PORT="${GUAC_DB_PORT:-5432}"
DB_PASS="${GUAC_DB_PASS:-${GUACAMOLE_DB_PASSWORD:-}}"

# Validation : vérifie qu'un argument est un entier positif
validate_id() {
    if ! [[ "$1" =~ ^[0-9]+$ ]]; then
        echo "ERREUR: '$1' n'est pas un ID numérique valide"
        exit 1
    fi
}

# Échappement SQL : double les apostrophes pour prévenir l'injection
sql_escape() {
    echo "${1//\'/\'\'}"
}

if [ -n "$DB_HOST" ]; then
    # Mode remote : client psql dockerise sur le reseau pomeguac-net
    if [ -z "$DB_PASS" ]; then
        echo "ERREUR: GUAC_DB_HOST defini mais GUAC_DB_PASS / GUACAMOLE_DB_PASSWORD absent" >&2
        exit 1
    fi
    _docker_psql() {
        docker run --rm --log-driver none -i --network pomeguac-net \
            -e PGPASSWORD="$DB_PASS" \
            postgres:15-alpine \
            psql -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -d "$DB_NAME" "$@"
    }
    psql_exec()  { _docker_psql -t -A -c "$1"; }
    psql_query() { _docker_psql -c "$1"; }
else
    psql_exec()  { docker exec "$DB_CONTAINER" psql -U "$DB_USER" -d "$DB_NAME" -t -A -c "$1"; }
    psql_query() { docker exec "$DB_CONTAINER" psql -U "$DB_USER" -d "$DB_NAME" -c "$1"; }
fi

case "${1:-help}" in
    list)
        echo "=== Connexions Guacamole ==="
        psql_query "
            SELECT
                c.connection_id AS id,
                c.connection_name AS name,
                c.protocol,
                (SELECT parameter_value FROM guacamole_connection_parameter
                 WHERE connection_id = c.connection_id AND parameter_name = 'hostname') AS host,
                (SELECT parameter_value FROM guacamole_connection_parameter
                 WHERE connection_id = c.connection_id AND parameter_name = 'enable-drive') AS drive
            FROM guacamole_connection c
            ORDER BY c.connection_name;
        "
        ;;

    show)
        if [ -z "$2" ]; then
            echo "Usage: $0 show <connection_id>"
            exit 1
        fi
        validate_id "$2"
        echo "=== Paramètres connexion ID $2 ==="
        psql_query "
            SELECT parameter_name, parameter_value
            FROM guacamole_connection_parameter
            WHERE connection_id = $2
            ORDER BY parameter_name;
        "
        ;;

    create-rdp)
        NAME="$(sql_escape "${2:?Nom requis}")"
        HOST="$(sql_escape "${3:?Hostname requis}")"
        USER_ESC="$(sql_escape "${4:-}")"
        PASS_ESC="$(sql_escape "${5:-}")"

        echo "Création connexion RDP: ${2} -> ${3}"

        # Créer la connexion
        CONN_ID=$(psql_exec "
            INSERT INTO guacamole_connection (connection_name, protocol)
            VALUES ('$NAME', 'rdp')
            RETURNING connection_id;
        ")

        validate_id "$CONN_ID"
        echo "Connexion créée avec ID: $CONN_ID"

        # Paramètres de base
        psql_exec "
            INSERT INTO guacamole_connection_parameter (connection_id, parameter_name, parameter_value) VALUES
            ($CONN_ID, 'hostname', '$HOST'),
            ($CONN_ID, 'port', '3389'),
            ($CONN_ID, 'security', 'any'),
            ($CONN_ID, 'ignore-cert', 'true'),
            ($CONN_ID, 'enable-drive', 'true'),
            ($CONN_ID, 'drive-path', '/drive/\${GUAC_USERNAME}'),
            ($CONN_ID, 'drive-name', 'Guacamole'),
            ($CONN_ID, 'create-drive-path', 'true');
        "

        # Credentials si fournis
        if [ -n "$USER_ESC" ]; then
            psql_exec "INSERT INTO guacamole_connection_parameter VALUES ($CONN_ID, 'username', '$USER_ESC');"
        fi
        if [ -n "$PASS_ESC" ]; then
            psql_exec "INSERT INTO guacamole_connection_parameter VALUES ($CONN_ID, 'password', '$PASS_ESC');"
        fi

        echo "Connexion RDP '${2}' créée avec drive isolation activé"
        ;;

    enable-drive)
        CONN_ID="${2:?ID connexion requis}"
        validate_id "$CONN_ID"

        echo "Activation drive isolation pour connexion $CONN_ID..."

        psql_exec "
            INSERT INTO guacamole_connection_parameter (connection_id, parameter_name, parameter_value)
            VALUES
                ($CONN_ID, 'enable-drive', 'true'),
                ($CONN_ID, 'drive-path', '/drive/\${GUAC_USERNAME}'),
                ($CONN_ID, 'drive-name', 'Guacamole'),
                ($CONN_ID, 'create-drive-path', 'true')
            ON CONFLICT (connection_id, parameter_name)
            DO UPDATE SET parameter_value = EXCLUDED.parameter_value;
        "

        echo "Drive isolation activé pour connexion $CONN_ID"
        ;;

    set-param)
        CONN_ID="${2:?ID connexion requis}"
        validate_id "$CONN_ID"
        PARAM_NAME="$(sql_escape "${3:?Nom paramètre requis}")"
        PARAM_VALUE="$(sql_escape "${4:?Valeur requise}")"

        psql_exec "
            INSERT INTO guacamole_connection_parameter (connection_id, parameter_name, parameter_value)
            VALUES ($CONN_ID, '$PARAM_NAME', '$PARAM_VALUE')
            ON CONFLICT (connection_id, parameter_name)
            DO UPDATE SET parameter_value = EXCLUDED.parameter_value;
        "

        echo "Paramètre '${3}' = '${4}' pour connexion $CONN_ID"
        ;;

    delete)
        CONN_ID="${2:?ID connexion requis}"
        validate_id "$CONN_ID"

        NAME=$(psql_exec "SELECT connection_name FROM guacamole_connection WHERE connection_id = $CONN_ID;")

        if [ -z "$NAME" ]; then
            echo "Connexion $CONN_ID non trouvée"
            exit 1
        fi

        read -p "Supprimer connexion '$NAME' (ID $CONN_ID) ? [y/N] " confirm
        if [ "$confirm" = "y" ] || [ "$confirm" = "Y" ]; then
            psql_exec "DELETE FROM guacamole_connection WHERE connection_id = $CONN_ID;"
            echo "Connexion '$NAME' supprimée"
        else
            echo "Annulé"
        fi
        ;;

    users)
        echo "=== Utilisateurs Guacamole ==="
        psql_query "
            SELECT
                e.entity_id,
                u.user_id,
                e.name AS username,
                u.disabled,
                u.expired
            FROM guacamole_user u
            JOIN guacamole_entity e ON u.entity_id = e.entity_id
            ORDER BY e.name;
        "
        ;;

    grant)
        CONN_ID="${2:?ID connexion requis}"
        validate_id "$CONN_ID"
        USERNAME="$(sql_escape "${3:?Username requis}")"

        ENTITY_ID=$(psql_exec "SELECT entity_id FROM guacamole_entity WHERE name = '$USERNAME' AND type = 'USER';")

        if [ -z "$ENTITY_ID" ]; then
            echo "Utilisateur '${3}' non trouvé"
            exit 1
        fi

        validate_id "$ENTITY_ID"

        psql_exec "
            INSERT INTO guacamole_connection_permission (entity_id, connection_id, permission)
            VALUES ($ENTITY_ID, $CONN_ID, 'READ')
            ON CONFLICT DO NOTHING;
        "

        echo "Accès accordé à '${3}' pour connexion $CONN_ID"
        ;;

    import-ini)
        # Import en lot depuis un fichier INI (format configparser).
        # Chaque [section] = 1 connexion. Clef 'protocol' requise. Clef 'group'
        # (optionnelle) cree/reutilise un connection_group organisationnel.
        # Toutes les autres clefs sont inserees dans guacamole_connection_parameter.
        # Variables Guacamole (${GUAC_USERNAME}, ${OIDC_USERNAME:LOWER}, etc.)
        # preservees telles quelles. Upsert par (group, name) : relance safe.
        INI="${2:?Usage: $0 import-ini <fichier.ini> [--dry-run]}"
        DRY_RUN=0
        [ "${3:-}" = "--dry-run" ] && DRY_RUN=1
        [ -f "$INI" ] || { echo "ERREUR: fichier $INI introuvable" >&2; exit 1; }

        # Parse l'INI en Python -> genere un script SQL sur stdout
        SQL=$(python3 - "$INI" <<'PYEOF'
import sys, configparser, re

def sql_escape(v):
    return str(v).replace("'", "''")

cp = configparser.RawConfigParser()
cp.optionxform = str  # Preserver la casse des clefs
with open(sys.argv[1], 'r', encoding='utf-8') as f:
    cp.read_file(f)

stmts = []
stmts.append("BEGIN;")

for section in cp.sections():
    params = dict(cp[section])
    name = section.strip()
    protocol = params.pop('protocol', 'rdp')
    group = params.pop('group', None)

    # Groupe (ORGANIZATIONAL, parent racine) — idempotent via WHERE NOT EXISTS
    # car ON CONFLICT ne matche pas quand parent_id IS NULL (PG : NULL != NULL)
    if group:
        gname = sql_escape(group.strip())
        stmts.append(
            f"INSERT INTO guacamole_connection_group (connection_group_name, type, parent_id) "
            f"SELECT '{gname}', 'ORGANIZATIONAL', NULL WHERE NOT EXISTS ("
            f"SELECT 1 FROM guacamole_connection_group "
            f"WHERE connection_group_name='{gname}' AND parent_id IS NULL);"
        )
        parent = (
            f"(SELECT connection_group_id FROM guacamole_connection_group "
            f"WHERE connection_group_name='{gname}' AND parent_id IS NULL LIMIT 1)"
        )
        parent_filter = (
            f"parent_id = (SELECT connection_group_id FROM guacamole_connection_group "
            f"WHERE connection_group_name='{gname}' AND parent_id IS NULL LIMIT 1)"
        )
    else:
        parent = "NULL"
        parent_filter = "parent_id IS NULL"

    nname = sql_escape(name)
    nprot = sql_escape(protocol)
    # Insert seulement si pas deja present (meme name + meme parent group)
    stmts.append(
        f"INSERT INTO guacamole_connection (connection_name, protocol, parent_id) "
        f"SELECT '{nname}', '{nprot}', {parent} WHERE NOT EXISTS ("
        f"SELECT 1 FROM guacamole_connection "
        f"WHERE connection_name='{nname}' AND {parent_filter});"
    )
    # Update protocol au cas ou il a change
    stmts.append(
        f"UPDATE guacamole_connection SET protocol='{nprot}' "
        f"WHERE connection_name='{nname}' AND {parent_filter};"
    )

    # Retrouver l'ID pour poser les params
    conn_id_expr = (
        f"(SELECT connection_id FROM guacamole_connection "
        f"WHERE connection_name='{nname}' AND {parent_filter} LIMIT 1)"
    )

    # Purger les parametres existants pour cette connexion (clean slate)
    stmts.append(
        f"DELETE FROM guacamole_connection_parameter WHERE connection_id = {conn_id_expr};"
    )

    for k, v in params.items():
        k_esc = sql_escape(k.strip())
        v_esc = sql_escape(v)
        stmts.append(
            f"INSERT INTO guacamole_connection_parameter (connection_id, parameter_name, parameter_value) "
            f"VALUES ({conn_id_expr}, '{k_esc}', '{v_esc}');"
        )

stmts.append("COMMIT;")
print("\n".join(stmts))
PYEOF
        )

        if [ $DRY_RUN -eq 1 ]; then
            echo "$SQL"
            echo ""
            echo "=== DRY RUN (pas d'execution) ==="
            echo "Connexions detectees : $(grep -c '^INSERT INTO guacamole_connection ' <<< "$SQL")"
            echo "Groupes detectes     : $(grep -c '^INSERT INTO guacamole_connection_group ' <<< "$SQL" | head -1)"
            exit 0
        fi

        echo "Import INI depuis $INI..."
        echo "$SQL" | {
            if [ -n "$DB_HOST" ]; then
                docker run --rm --log-driver none -i --network pomeguac-net \
                    -e PGPASSWORD="$DB_PASS" \
                    postgres:15-alpine \
                    psql -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -d "$DB_NAME" -v ON_ERROR_STOP=1
            else
                docker exec -i "$DB_CONTAINER" psql -U "$DB_USER" -d "$DB_NAME" -v ON_ERROR_STOP=1
            fi
        }
        echo ""
        echo "=== Import termine. Lister les connexions : $0 list ==="
        ;;

    help|*)
        echo "Usage: $0 <command> [options]"
        echo ""
        echo "Commands:"
        echo "  list                          - Lister toutes les connexions"
        echo "  show <id>                     - Voir les paramètres d'une connexion"
        echo "  create-rdp <name> <host> [user] [pass] - Créer connexion RDP avec drive"
        echo "  import-ini <fichier.ini> [--dry-run] - Import en lot (format configparser)"
        echo "  enable-drive <id>             - Activer drive isolation"
        echo "  set-param <id> <name> <value> - Définir un paramètre"
        echo "  delete <id>                   - Supprimer une connexion"
        echo "  users                         - Lister les utilisateurs"
        echo "  grant <conn_id> <username>    - Accorder accès à un utilisateur"
        echo ""
        echo "Paramètres drive disponibles:"
        echo "  enable-drive       - true/false"
        echo "  drive-path         - /drive/\${GUAC_USERNAME} (isolation par user)"
        echo "  drive-name         - Nom affiché dans Windows"
        echo "  create-drive-path  - true/false"
        echo "  disable-download   - true/false"
        echo "  disable-upload     - true/false"
        ;;
esac
