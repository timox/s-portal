#!/usr/bin/env python3
"""Acces base de donnees PostgreSQL (Guacamole multi-sources) + schema credentials."""

import logging

import psycopg2
from psycopg2.extras import RealDictCursor

from config import (
    DB_HOST, DB_PORT, DB_NAME, DB_USER, DB_PASS, EXTRA_DBS,
    GUACAMOLE_DB_INFO,
    DB_CONNECT_TIMEOUT, DB_STATEMENT_TIMEOUT_MS,
    CREDENTIALS_EXPIRY_HOURS, TTL_MIN_HOURS, TTL_MAX_HOURS,
)

logger = logging.getLogger(__name__)


def get_db_connection(db_info=None):
    """Connexion a la base PostgreSQL (principale ou extra)
    db_info: dict optionnel {host, port, dbname, user, password} pour base supplementaire
    """
    _opts = f'-c statement_timeout={DB_STATEMENT_TIMEOUT_MS}'
    if db_info:
        return psycopg2.connect(
            host=db_info['host'],
            port=db_info['port'],
            dbname=db_info['dbname'],
            user=db_info['user'],
            password=db_info['password'],
            cursor_factory=RealDictCursor,
            connect_timeout=DB_CONNECT_TIMEOUT,
            options=_opts
        )
    return psycopg2.connect(
        host=DB_HOST,
        port=DB_PORT,
        dbname=DB_NAME,
        user=DB_USER,
        password=DB_PASS,
        cursor_factory=RealDictCursor,
        connect_timeout=DB_CONNECT_TIMEOUT,
        options=_opts
    )


def get_guacamole_connection(source=None):
    """Connexion a une base GUACAMOLE (app externe). C'est l'UNIQUE porte d'entree
    vers les tables guacamole_* : jamais via get_db_connection() (qui = base portail).
    source=None -> instance Guacamole locale (GUACAMOLE_DB_INFO) ; sinon nom d'une
    source declaree dans EXTRA_DBS. Leve ValueError si la source est inconnue."""
    if source in (None, 'local', 'guacamole'):
        if GUACAMOLE_DB_INFO is None:
            raise ValueError("Source Guacamole locale non configuree (GUACAMOLE_DB_*)")
        return get_db_connection(GUACAMOLE_DB_INFO)
    for db in EXTRA_DBS:
        if db['name'] == source:
            return get_db_connection(db)
    raise ValueError(f"Source Guacamole inconnue: {source}")


def get_all_db_sources():
    """Sources GUACAMOLE (pour resoudre/lister les connexions guacamole_*).
    'local' porte desormais un db_info EXPLICITE (instance Guacamole locale) : le
    defaut None est reserve a la base PORTAIL, ce n'est plus Guacamole."""
    sources = [{'name': 'local', 'db_info': GUACAMOLE_DB_INFO}]
    for db in EXTRA_DBS:
        sources.append({'name': db['name'], 'db_info': db})
    return sources


class SourceError(ValueError):
    """Resolution de source impossible. Sous-classe ValueError : les appelants
    historiques qui font `except ValueError` continuent de la rattraper."""
    code = 'source_error'


class SourceRequired(SourceError):
    code = 'source_required'

    def __init__(self):
        super().__init__("source requise : une connexion est identifiee par (source, connection_id)")


class UnknownSource(SourceError):
    code = 'unknown_source'

    def __init__(self, source):
        super().__init__(f"source Guacamole inconnue: {source}")


def find_db_for_connection(connection_id, source_hint=None):
    """Resout la base d'une connexion PAR SA SOURCE.

    La source est OBLIGATOIRE. Deux bases Guacamole attribuent leurs
    connection_id par sequences independantes : sans source, l'identifiant 42
    designe deux connexions differentes et une reparation, un detachement ou une
    modification partirait dans la mauvaise base — silencieusement, puisque
    l'appel reussirait. Il n'existe donc plus de balayage : une source absente
    ou inconnue est refusee.

    Retourne (db_info, source_name). Leve SourceRequired ou UnknownSource
    (toutes deux ValueError).
    """
    if not source_hint:
        raise SourceRequired()

    for src in get_all_db_sources():
        if src['name'] == source_hint:
            return src['db_info'], src['name']

    raise UnknownSource(source_hint)


def user_can_read_connection(cur, username, connection_id):
    """Verifie que l'utilisateur possede la permission READ (directe ou via un
    groupe d'utilisateurs Guacamole) sur la connexion ciblee.

    SECURITE (anti-IDOR) : sans ce controle, n'importe quel utilisateur
    authentifie peut, en enumerant connection_id, ecrire/effacer les credentials
    ou lancer des sessions sur des connexions partagees qui ne lui sont pas
    accordees. La clause `WHERE username = %s` des tables credentials ne prouve
    PAS l'autorisation sur la connexion Guacamole.

    Le curseur doit pointer sur la base qui contient la connexion. Memes regles
    que la vue `/api/connections` (permissions directes UNION via user_group).
    """
    cur.execute("""
        SELECT EXISTS (
            SELECT 1
            FROM guacamole_connection_permission cp
            JOIN guacamole_entity e ON e.entity_id = cp.entity_id
            WHERE cp.connection_id = %s AND cp.permission = 'READ'
              AND e.type = 'USER' AND e.name = %s

            UNION

            SELECT 1
            FROM guacamole_connection_permission cp
            JOIN guacamole_entity e ON e.entity_id = cp.entity_id
            JOIN guacamole_user_group ug ON ug.entity_id = e.entity_id
            JOIN guacamole_user_group_member ugm ON ugm.user_group_id = ug.user_group_id
            JOIN guacamole_entity ue ON ue.entity_id = ugm.member_entity_id
            WHERE cp.connection_id = %s AND cp.permission = 'READ'
              AND ue.type = 'USER' AND ue.name = %s
        ) AS allowed
    """, (connection_id, username, connection_id, username))
    row = cur.fetchone()
    return bool(row and row['allowed'])


def get_local_db_info():
    """Retourne les parametres de connexion a la base locale (credentials sont toujours stockes localement)."""
    return {
        'host': DB_HOST,
        'port': DB_PORT,
        'dbname': DB_NAME,
        'user': DB_USER,
        'password': DB_PASS,
    }


def _ensure_settings_table(cur):
    """Migration idempotente : table pomeguac_settings (key/value globale).

    Cree dans la DB locale Guacamole uniquement (pas les DB satellites).
    Stocke la politique TTL editable par l'admin. Une valeur absente est
    silencieusement remplacee par CREDENTIALS_EXPIRY_HOURS (env fallback).
    """
    cur.execute("""
        CREATE TABLE IF NOT EXISTS pomeguac_settings (
            key VARCHAR(64) PRIMARY KEY,
            value TEXT NOT NULL,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_by VARCHAR(255)
        )
    """)
    cur.execute("""
        INSERT INTO pomeguac_settings (key, value, updated_by)
        VALUES ('credential_ttl_hours', %s, 'bootstrap')
        ON CONFLICT (key) DO NOTHING
    """, (str(CREDENTIALS_EXPIRY_HOURS),))


def get_effective_ttl_hours():
    """TTL effectif (heures) : lit pomeguac_settings.credential_ttl_hours,
    fallback CREDENTIALS_EXPIRY_HOURS (env) si table/clé absente.

    Pas de cache : appele rarement (a chaque save credential ou launch),
    le SELECT par PK est negligeable.
    """
    conn = None
    cur = None
    try:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute(
            "SELECT value FROM pomeguac_settings WHERE key = 'credential_ttl_hours'"
        )
        row = cur.fetchone()
        if row and row.get('value'):
            try:
                return max(TTL_MIN_HOURS, min(TTL_MAX_HOURS, int(row['value'])))
            except (TypeError, ValueError):
                pass
    except Exception as e:
        logger.warning(f"get_effective_ttl_hours fallback (db error): {e}")
    finally:
        if cur:
            cur.close()
        if conn:
            conn.close()
    return CREDENTIALS_EXPIRY_HOURS


def _ensure_named_cred_schema(cur):
    """Migration idempotente pour les credentials nommes.
    Ajoute la colonne cred_name + l'index unique partiel.
    Suppose que la table user_connection_credentials existe (creee par
    save_credential ou save_default_credential). Sans table, ne fait rien."""
    # Ne rien faire si la table n'existe pas encore
    cur.execute("""
        SELECT EXISTS (
            SELECT 1 FROM information_schema.tables
            WHERE table_name = 'user_connection_credentials'
        )
    """)
    if not cur.fetchone()['exists']:
        return False

    try:
        cur.execute("""
            ALTER TABLE user_connection_credentials
            ADD COLUMN IF NOT EXISTS cred_name VARCHAR(100)
        """)
        # is_default peut manquer sur des tables creees par l'ancien save_credential
        cur.execute("""
            ALTER TABLE user_connection_credentials
            ADD COLUMN IF NOT EXISTS is_default BOOLEAN
        """)
        # connection_id doit etre nullable pour les creds nommes ET default
        cur.execute("""
            ALTER TABLE user_connection_credentials
            ALTER COLUMN connection_id DROP NOT NULL
        """)
        cur.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS ucc_username_cred_name_uniq
            ON user_connection_credentials (username, cred_name)
            WHERE cred_name IS NOT NULL
        """)
        return True
    except Exception as e:
        logger.warning(f"Erreur migration cred_name: {e}")
        return False


def _ensure_ucc_table(cur):
    """Cree la table user_connection_credentials si absente (schema minimal).
    Permet d'initialiser une base extra ou la premiere ecriture de cred nomme
    se fait avant toute autre ecriture."""
    cur.execute("""
        SELECT EXISTS (
            SELECT 1 FROM information_schema.tables
            WHERE table_name = 'user_connection_credentials'
        )
    """)
    if not cur.fetchone()['exists']:
        cur.execute("""
            CREATE TABLE user_connection_credentials (
                id SERIAL PRIMARY KEY,
                username VARCHAR(255) NOT NULL,
                connection_id INTEGER,
                ad_login VARCHAR(255),
                encrypted_password TEXT,
                encryption_iv TEXT,
                expires_in_hours INTEGER DEFAULT 8,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                is_active BOOLEAN DEFAULT TRUE,
                is_default BOOLEAN,
                UNIQUE(username, connection_id)
            )
        """)


def ensure_schema(cur, is_local=False):
    """Schema canonique credentials-api applique au BOOT sur chaque source DB.

    Centralise le DDL qui etait cree paresseusement et de facon divergente par
    save_credential / _ensure_ucc_table / _ensure_named_cred_schema (3
    definitions differentes de la meme table selon le 1er chemin d'ecriture).
    En creant la forme canonique COMPLETE des le demarrage, les `_ensure_*`
    par-requete deviennent des no-ops et la divergence de schema disparait.
    Idempotent (IF NOT EXISTS / ADD COLUMN IF NOT EXISTS).
    `is_local` : seule la base locale recoit la table pomeguac_settings (TTL
    admin), lue uniquement via la connexion locale.
    """
    cur.execute("""
        CREATE TABLE IF NOT EXISTS user_connection_credentials (
            id SERIAL PRIMARY KEY,
            username VARCHAR(255) NOT NULL,
            connection_id INTEGER,
            ad_login VARCHAR(255),
            encrypted_password TEXT,
            encryption_iv TEXT,
            expires_in_hours INTEGER DEFAULT 8,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            is_active BOOLEAN DEFAULT TRUE,
            is_default BOOLEAN,
            cred_name VARCHAR(100),
            UNIQUE(username, connection_id)
        )
    """)
    # Normalisation des tables pre-existantes (anciennes versions : connection_id
    # NOT NULL, ou sans is_default/cred_name).
    cur.execute("ALTER TABLE user_connection_credentials ADD COLUMN IF NOT EXISTS is_default BOOLEAN")
    cur.execute("ALTER TABLE user_connection_credentials ADD COLUMN IF NOT EXISTS cred_name VARCHAR(100)")
    cur.execute("ALTER TABLE user_connection_credentials ALTER COLUMN connection_id DROP NOT NULL")
    cur.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS ucc_username_cred_name_uniq
        ON user_connection_credentials (username, cred_name)
        WHERE cred_name IS NOT NULL
    """)
    if is_local:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS pomeguac_settings (
                key VARCHAR(64) PRIMARY KEY,
                value TEXT NOT NULL,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_by VARCHAR(255)
            )
        """)
        cur.execute("""
            INSERT INTO pomeguac_settings (key, value, updated_by)
            VALUES ('credential_ttl_hours', %s, 'bootstrap')
            ON CONFLICT (key) DO NOTHING
        """, (str(CREDENTIALS_EXPIRY_HOURS),))

        # --- Modele v3 (credential_account / binding / ownership) ---
        # Tables creees par schema-v3.sql en prod ; recreees ici (idempotent)
        # pour les deploiements neufs. Le stockage credential (credential_store)
        # en depend. Local uniquement (les credentials vivent dans la base locale).
        cur.execute("""
            CREATE TABLE IF NOT EXISTS pomeguac_credential_account (
                id SERIAL PRIMARY KEY,
                owner_username VARCHAR(255) NOT NULL,
                label VARCHAR(100) NOT NULL,
                login VARCHAR(255) NOT NULL,
                encrypted_password TEXT NOT NULL,
                encryption_nonce TEXT NOT NULL,
                expires_in_hours INTEGER NOT NULL DEFAULT 8,
                is_active BOOLEAN NOT NULL DEFAULT TRUE,
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                CONSTRAINT unique_owner_label UNIQUE (owner_username, label)
            )
        """)
        cur.execute("CREATE INDEX IF NOT EXISTS idx_pca_owner_active ON pomeguac_credential_account(owner_username, is_active)")
        # cred_type : ancien champ mono-valeur (conserve pour migration-au-read).
        cur.execute("ALTER TABLE pomeguac_credential_account ADD COLUMN IF NOT EXISTS cred_type VARCHAR(32)")
        # tags : libelles libres multi-valeurs avec couleur, JSON [{"label","color"}].
        # Remplace cred_type. Migration idempotente : NULL/absent = aucun tag.
        cur.execute("ALTER TABLE pomeguac_credential_account ADD COLUMN IF NOT EXISTS tags TEXT")
        # auth_method : 'password' (defaut, tous les comptes existants) ou
        # 'ssh_key' - mutuellement exclusif avec le mot de passe. Le secret
        # lui-meme (password OU private_key/passphrase) vit dans OpenBao,
        # jamais ici (cf. openbao_store.py).
        cur.execute("ALTER TABLE pomeguac_credential_account ADD COLUMN IF NOT EXISTS auth_method VARCHAR(16) NOT NULL DEFAULT 'password'")
        cur.execute("""
            CREATE TABLE IF NOT EXISTS pomeguac_credential_binding (
                id SERIAL PRIMARY KEY,
                owner_username VARCHAR(255) NOT NULL,
                source VARCHAR(100) NOT NULL,
                connection_id INTEGER NOT NULL,
                credential_account_id INTEGER NOT NULL
                    REFERENCES pomeguac_credential_account(id) ON DELETE CASCADE,
                binding_type VARCHAR(32) NOT NULL DEFAULT 'explicit',
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                CONSTRAINT unique_user_source_connection UNIQUE (owner_username, source, connection_id)
            )
        """)
        cur.execute("CREATE INDEX IF NOT EXISTS idx_pcb_source_connection ON pomeguac_credential_binding(source, connection_id)")
        cur.execute("""
            CREATE TABLE IF NOT EXISTS pomeguac_connection_ownership (
                id SERIAL PRIMARY KEY,
                source VARCHAR(100) NOT NULL,
                connection_id INTEGER NOT NULL,
                owner_username VARCHAR(255) NOT NULL,
                origin_source VARCHAR(100),
                origin_template_id INTEGER,
                ownership_type VARCHAR(32) NOT NULL DEFAULT 'personal_clone',
                created_by VARCHAR(255),
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                CONSTRAINT unique_source_connection UNIQUE (source, connection_id)
            )
        """)
        cur.execute("CREATE INDEX IF NOT EXISTS idx_pco_source_connection ON pomeguac_connection_ownership(source, connection_id)")

        # --- Modele v4 (packs de connexions) ---
        # Un pack N'EST PAS un objet portail : c'est un sous-groupe de connexions
        # prepare dans Guacamole sous TEMPLATES/PACKS/PACK-* (sa composition vit
        # dans Guacamole). La base portail ne garde que ce que Guacamole ne
        # modelise pas : la DISTRIBUTION (quel groupe/user recoit quel pack et en
        # quel mode) et la PROVENANCE des copies. Le pack est designe par
        # (pack_source, pack_name) -- stable si le groupe Guacamole est recree.
        # Voir docs/03-architecture/CONNECTION-PACKS-CONTRAT.md.
        # Base portail uniquement (comme credential_account/binding/ownership).
        cur.execute("""
            CREATE TABLE IF NOT EXISTS pomeguac_connection_pack_assignment (
                id SERIAL PRIMARY KEY,
                pack_source VARCHAR(100) NOT NULL,
                pack_name VARCHAR(150) NOT NULL,
                subject_type VARCHAR(16) NOT NULL,
                subject_id VARCHAR(255) NOT NULL,
                mode VARCHAR(16) NOT NULL DEFAULT 'optional',
                created_by VARCHAR(255),
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                CONSTRAINT unique_pack_subject UNIQUE (pack_source, pack_name, subject_type, subject_id),
                CONSTRAINT chk_pack_subject_type CHECK (subject_type IN ('user','group')),
                CONSTRAINT chk_pack_mode CHECK (mode IN ('mandatory','optional'))
            )
        """)
        cur.execute("CREATE INDEX IF NOT EXISTS idx_pcpa_subject ON pomeguac_connection_pack_assignment(subject_type, subject_id)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_pcpa_pack ON pomeguac_connection_pack_assignment(pack_source, pack_name)")
        cur.execute("""
            CREATE TABLE IF NOT EXISTS pomeguac_connection_pack_selection (
                id SERIAL PRIMARY KEY,
                owner_username VARCHAR(255) NOT NULL,
                pack_source VARCHAR(100) NOT NULL,
                pack_name VARCHAR(150) NOT NULL,
                selected BOOLEAN NOT NULL DEFAULT TRUE,
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                CONSTRAINT unique_owner_pack UNIQUE (owner_username, pack_source, pack_name)
            )
        """)
        cur.execute("CREATE INDEX IF NOT EXISTS idx_pcps_owner ON pomeguac_connection_pack_selection(owner_username)")

        # Metadonnees PORTAIL d'un pack (le pack lui-meme = sous-groupe Guacamole,
        # sans place pour ca) : description libre + icone optionnelle (emoji court).
        # Purement descriptif : ne change ni composition, ni distribution, ni acces.
        cur.execute("""
            CREATE TABLE IF NOT EXISTS pomeguac_connection_pack_meta (
                pack_source VARCHAR(100) NOT NULL,
                pack_name VARCHAR(150) NOT NULL,
                description TEXT,
                icon VARCHAR(32),
                updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                CONSTRAINT unique_pack_meta UNIQUE (pack_source, pack_name)
            )
        """)

        # Extension de provenance : une connexion copiee depuis un pack porte
        # ownership_type='pack_managed' + le pack d'origine (pack_source, pack_name).
        # Pas de table d'instances concurrente : ownership reste la source de
        # verite du grain (source, connection_id). Le reconciliateur (P1.4) ne
        # retire que des lignes pack_managed non personnalisees.
        cur.execute("ALTER TABLE pomeguac_connection_ownership ADD COLUMN IF NOT EXISTS pack_source VARCHAR(100)")
        cur.execute("ALTER TABLE pomeguac_connection_ownership ADD COLUMN IF NOT EXISTS pack_name VARCHAR(150)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_pco_pack ON pomeguac_connection_ownership(pack_source, pack_name)")

        # Etat de gestion d'une copie (lot F). `managed` = suivie, reparable
        # depuis son modele ; `detached` = autonome, conservee telle quelle et
        # EXCLUE de toute reparation ou suppression automatique. Le detachement
        # est une decision, donc il est audite. `origin_fingerprint` = empreinte
        # de la COUCHE MODELE lors de la derniere reparation : elle dit ce que la
        # copie etait censee refleter, pas ce qu'elle contient.
        cur.execute("ALTER TABLE pomeguac_connection_ownership "
                    "ADD COLUMN IF NOT EXISTS management_state VARCHAR(16) NOT NULL DEFAULT 'managed'")
        cur.execute("ALTER TABLE pomeguac_connection_ownership ADD COLUMN IF NOT EXISTS origin_fingerprint VARCHAR(64)")
        cur.execute("ALTER TABLE pomeguac_connection_ownership ADD COLUMN IF NOT EXISTS detached_at TIMESTAMP")
        cur.execute("ALTER TABLE pomeguac_connection_ownership ADD COLUMN IF NOT EXISTS detached_by VARCHAR(255)")
        cur.execute("ALTER TABLE pomeguac_connection_ownership ADD COLUMN IF NOT EXISTS detach_reason TEXT")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_pco_state ON pomeguac_connection_ownership(management_state)")

        # --- Carnet d'affectations du bastion ephemere (navigateur jetable) ---
        # Le Guacamole bastion (.90) est json-auth-only : il n'a PAS de base JDBC.
        # Le lien user -> conteneur (cname/port) ne peut donc plus vivre dans
        # guacamole_* ; il vit ici, dans le store PORTAIL. Le launch construit la
        # connexion INLINE dans le token json-auth (aucune connexion en base .90).
        # cname UNIQUE = un conteneur = une affectation (upsert sur cname).
        cur.execute("""
            CREATE TABLE IF NOT EXISTS pomeguac_bastion_assignment (
                id SERIAL PRIMARY KEY,
                username TEXT NOT NULL,
                cname TEXT NOT NULL UNIQUE,
                port INTEGER,
                host TEXT,
                url TEXT,
                name TEXT,
                variant TEXT,
                mode TEXT NOT NULL DEFAULT 'admin',
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)
        cur.execute("CREATE INDEX IF NOT EXISTS idx_pba_username ON pomeguac_bastion_assignment(username)")
        # mode : 'admin' (affecte par un admin, cycle de vie manuel — INCHANGE) ou
        # 'self' (self-service, un par user, soumis au menage TTL). ADD COLUMN
        # idempotent pour les bases anterieures a cette colonne.
        cur.execute("ALTER TABLE pomeguac_bastion_assignment ADD COLUMN IF NOT EXISTS mode TEXT NOT NULL DEFAULT 'admin'")

        # Declaration d'anomalie par un correspondant (routes/anomalies.py).
        # window_from/window_to en TIMESTAMP naif (pas TIMESTAMPTZ) : coherent avec
        # le parsing sans fuseau de api_v2.py::_logs_archive, pour que l'archive
        # regeneree a posteriori corresponde exactement a la fenetre enregistree.
        # Pas de colonne de lien vers le changelog : la conversion SUPPRIME la ligne
        # (DELETE), l'historique de la conversion/rejet vit dans session_trace.
        cur.execute("""
            CREATE TABLE IF NOT EXISTS pomeguac_anomaly_report (
                id SERIAL PRIMARY KEY,
                reported_by TEXT NOT NULL,
                title TEXT NOT NULL,
                description TEXT NOT NULL,
                window_from TIMESTAMP NOT NULL,
                window_to TIMESTAMP NOT NULL,
                status TEXT NOT NULL DEFAULT 'open',
                created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                resolved_at TIMESTAMP,
                resolved_by TEXT,
                CONSTRAINT chk_anomaly_status CHECK (status IN ('open', 'resolved'))
            )
        """)
        cur.execute("CREATE INDEX IF NOT EXISTS idx_par_reported_by ON pomeguac_anomaly_report(reported_by)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_par_status ON pomeguac_anomaly_report(status)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_par_created_at ON pomeguac_anomaly_report(created_at DESC)")

        # Documents utiles (routes/documents.py) : petits fichiers des correspondants.
        cur.execute("""
            CREATE TABLE IF NOT EXISTS pomeguac_document (
                id SERIAL PRIMARY KEY,
                filename TEXT NOT NULL,
                size_bytes INTEGER NOT NULL,
                data BYTEA NOT NULL,
                uploaded_by TEXT NOT NULL,
                uploaded_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # Roles a perimetre : chaque document porte son ROLE EMETTEUR, qui fixe sa
        # population. Les documents anterieurs sont rattaches au role
        # `correspondants` (decision du 06/11/2026). Idempotent, rien n'est perdu.
        cur.execute("ALTER TABLE pomeguac_document ADD COLUMN IF NOT EXISTS role TEXT")
        cur.execute("UPDATE pomeguac_document SET role = %s WHERE role IS NULL",
                    (LEGACY_ISSUING_ROLE,))
        cur.execute("ALTER TABLE pomeguac_document ALTER COLUMN role SET NOT NULL")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_document_role ON pomeguac_document(role)")

        # Annonce : une par role emetteur (cle 'announcement:<role>'). L'annonce
        # unique anterieure ('announcement') est RENOMMEE vers le role
        # `correspondants` (meme decision), sans ecraser une annonce deja migree.
        cur.execute("""
            UPDATE pomeguac_settings SET key = %s
            WHERE key = 'announcement'
              AND NOT EXISTS (SELECT 1 FROM pomeguac_settings WHERE key = %s)
        """, (ANNOUNCEMENT_KEY_PREFIX + LEGACY_ISSUING_ROLE,
              ANNOUNCEMENT_KEY_PREFIX + LEGACY_ISSUING_ROLE))

        # Onglets de console : un reglage par role ('console:role_tabs:<role>').
        # Le reglage unique des correspondants ('console:corr_tabs') est RENOMME
        # vers le role `correspondants`, sans ecraser un reglage deja migre.
        cur.execute("""
            UPDATE pomeguac_settings SET key = %s
            WHERE key = 'console:corr_tabs'
              AND NOT EXISTS (SELECT 1 FROM pomeguac_settings WHERE key = %s)
        """, ('console:role_tabs:' + LEGACY_ISSUING_ROLE,
              'console:role_tabs:' + LEGACY_ISSUING_ROLE))


# Role emetteur des annonces et documents anterieurs aux roles a perimetre
# (decision du 06/11/2026). Seul identifiant de role ecrit dans le code : il ne
# sert qu'a cette migration, jamais a une autorisation. Si l'inventaire ne
# declare pas ce role, ces elements ne sont visibles que des admins.
LEGACY_ISSUING_ROLE = 'correspondants'
ANNOUNCEMENT_KEY_PREFIX = 'announcement:'

# Attributs Guacamole d'une connexion publiee comme application.
PUBLICATION_GROUPS_ATTR = 'portail-groups'
PUBLICATION_LABEL_ATTR = 'portail-label'
PUBLICATION_ICON_ATTR = 'portail-icon'
PUBLICATION_CATEGORY_ATTR = 'portail-category'


def migrate_publication_groups(default_group):
    """Publications anterieures aux groupes cibles : une connexion qui porte un
    libelle (`portail-label`) sans `portail-groups` recoit [default_group] — le
    groupe des utilisateurs du portail, soit le meme public qu'avant (decision du
    06/11/2026). Idempotent : une publication qui a deja ses groupes n'est pas
    touchee. Une source injoignable est journalisee ; ses publications restent
    sans groupes, donc servies a personne (fermer en cas de doute)."""
    import json as _json
    value = _json.dumps([default_group])
    for src in get_all_db_sources():
        if not src.get('db_info'):
            continue
        conn = None
        try:
            conn = get_db_connection(src['db_info'])
            cur = conn.cursor()
            cur.execute("""
                INSERT INTO guacamole_connection_attribute
                    (connection_id, attribute_name, attribute_value)
                SELECT a.connection_id, %s, %s
                FROM guacamole_connection_attribute a
                WHERE a.attribute_name = %s AND a.attribute_value <> ''
                  AND NOT EXISTS (
                      SELECT 1 FROM guacamole_connection_attribute g
                      WHERE g.connection_id = a.connection_id AND g.attribute_name = %s)
                ON CONFLICT (connection_id, attribute_name) DO NOTHING
            """, (PUBLICATION_GROUPS_ATTR, value, PUBLICATION_LABEL_ATTR,
                  PUBLICATION_GROUPS_ATTR))
            n = cur.rowcount
            conn.commit()
            if n:
                logger.info("publications : %d connexion(s) rattachee(s) a %s (source %s)",
                            n, default_group, src['name'])
        except Exception as e:
            logger.error("publications : migration des groupes impossible (source %s) : %s",
                         src['name'], e)
        finally:
            if conn:
                conn.close()


def is_published_connection(cur, connection_id):
    """Vrai si la connexion est publiee comme application (groupes cibles poses)."""
    cur.execute("""
        SELECT 1 FROM guacamole_connection_attribute
        WHERE connection_id = %s AND attribute_name = %s AND attribute_value <> ''
    """, (connection_id, PUBLICATION_GROUPS_ATTR))
    return cur.fetchone() is not None


def published_connections(cur):
    """Connexions publiees comme application (groupes cibles poses), avec leurs
    attributs de publication bruts : libelle, icone, categorie, groupes (JSON).
    Lecteurs : le catalogue (/api/catalogue) et la gestion admin des
    publications."""
    cur.execute("""
        SELECT c.connection_id, c.connection_name,
               max(CASE WHEN a.attribute_name = %s THEN a.attribute_value END) AS label,
               max(CASE WHEN a.attribute_name = %s THEN a.attribute_value END) AS icon,
               max(CASE WHEN a.attribute_name = %s THEN a.attribute_value END) AS category,
               max(CASE WHEN a.attribute_name = %s THEN a.attribute_value END) AS groups
        FROM guacamole_connection c
        JOIN guacamole_connection_attribute a ON a.connection_id = c.connection_id
        WHERE c.connection_id IN (
            SELECT connection_id FROM guacamole_connection_attribute
            WHERE attribute_name = %s AND attribute_value <> ''
        )
        GROUP BY c.connection_id, c.connection_name
    """, (PUBLICATION_LABEL_ATTR, PUBLICATION_ICON_ATTR, PUBLICATION_CATEGORY_ATTR,
          PUBLICATION_GROUPS_ATTR, PUBLICATION_GROUPS_ATTR))
    return cur.fetchall()


def published_connection_ids(cur, connection_ids):
    """Sous-ensemble de connection_ids publies comme application (meme critere
    que is_published_connection), en une requete pour une liste."""
    if not connection_ids:
        return set()
    cur.execute("""
        SELECT connection_id FROM guacamole_connection_attribute
        WHERE connection_id = ANY(%s) AND attribute_name = %s AND attribute_value <> ''
    """, (list(connection_ids), PUBLICATION_GROUPS_ATTR))
    return {r['connection_id'] for r in cur.fetchall()}


def connection_read_groups(cur, connection_ids):
    """Groupes Guacamole portant READ sur chaque connexion : {id: [noms]}.
    Le droit de lancement d'une publication (grant_publication_read)."""
    if not connection_ids:
        return {}
    cur.execute("""
        SELECT p.connection_id, e.name
        FROM guacamole_connection_permission p
        JOIN guacamole_entity e ON e.entity_id = p.entity_id
        WHERE p.connection_id = ANY(%s) AND p.permission = 'READ'
          AND e.type = 'USER_GROUP'
    """, (list(connection_ids),))
    out = {}
    for r in cur.fetchall():
        out.setdefault(r['connection_id'], []).append(r['name'])
    return out


def read_settings(keys):
    """Valeurs JSON de pomeguac_settings pour ces cles : {cle: valeur}. LEVE si la
    base est injoignable : un diagnostic ne remplace pas une valeur illisible par
    une valeur vide."""
    import json
    conn = get_db_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT key, value FROM pomeguac_settings WHERE key = ANY(%s)",
                    (list(keys),))
        return {r['key']: json.loads(r['value']) for r in cur.fetchall() if r['value']}
    finally:
        conn.close()


def grant_publication_read(cur, connection_id, groups):
    """Droit de lancement d'une connexion publiee : READ porte par le groupe
    Guacamole homonyme de chaque groupe cible, cree s'il manque. Idempotent.

    Les droits viennent des groupes cibles SEULS, jamais du createur : chaque
    lanceur injecte son propre credential (resolve_for_launch). Le droit
    n'atteint un membre qu'une fois son appartenance projetee en base
    (sync_user_groups, fait a la consultation et au lancement)."""
    for groupe in groups:
        cur.execute("""
            INSERT INTO guacamole_entity (name, type) VALUES (%s, 'USER_GROUP')
            ON CONFLICT (name, type) DO NOTHING
        """, (groupe,))
        cur.execute("""
            INSERT INTO guacamole_user_group (entity_id)
            SELECT entity_id FROM guacamole_entity WHERE name = %s AND type = 'USER_GROUP'
            ON CONFLICT DO NOTHING
        """, (groupe,))
        cur.execute("""
            INSERT INTO guacamole_connection_permission (entity_id, connection_id, permission)
            SELECT entity_id, %s, 'READ' FROM guacamole_entity
            WHERE name = %s AND type = 'USER_GROUP'
            ON CONFLICT DO NOTHING
        """, (connection_id, groupe))


def revoke_publication_read(cur, connection_id, groups):
    """Retire le READ porte par ces groupes sur la connexion (groupe retire de
    la publication, ou depublication). Les groupes eux-memes sont conserves."""
    if not groups:
        return
    cur.execute("""
        DELETE FROM guacamole_connection_permission p
        USING guacamole_entity e
        WHERE p.entity_id = e.entity_id AND e.type = 'USER_GROUP'
          AND p.connection_id = %s AND p.permission = 'READ'
          AND e.name = ANY(%s)
    """, (connection_id, list(groups)))


def backfill_publication_read():
    """Publications anterieures au 09/11/2026 : elles n'etaient que de
    l'affichage. Accorde a leurs groupes cibles le droit READ qu'une
    publication porte desormais, et retire les identifiants stockes dans la
    connexion. Idempotent, journalise par source."""
    import json as _json
    for src in get_all_db_sources():
        if not src.get('db_info'):
            continue
        conn = None
        try:
            conn = get_db_connection(src['db_info'])
            cur = conn.cursor()
            cur.execute("""
                SELECT connection_id, attribute_value FROM guacamole_connection_attribute
                WHERE attribute_name = %s
            """, (PUBLICATION_GROUPS_ATTR,))
            rows = cur.fetchall()
            for row in rows:
                try:
                    groups = _json.loads(row['attribute_value'] or '[]')
                except (TypeError, ValueError):
                    continue
                if isinstance(groups, list):
                    grant_publication_read(cur, row['connection_id'],
                                           [g for g in groups if isinstance(g, str) and g])
                # Une application n'embarque aucune identite (cf. set_application).
                cur.execute("""
                    DELETE FROM guacamole_connection_parameter
                    WHERE connection_id = %s AND parameter_name IN
                        ('username', 'password', 'gateway-username', 'gateway-password')
                """, (row['connection_id'],))
            conn.commit()
        except Exception as e:
            logger.error("publications : droits READ des groupes non poses (source %s) : %s",
                         src['name'], e)
        finally:
            if conn:
                conn.close()


def bootstrap_schema():
    """Cree le schema PORTAIL (settings, credentials v3, ownership, user_connection_
    credentials) sur la base PORTAIL (connexion par defaut) au demarrage.

    Les tables guacamole_* ne sont PAS gerees ici : Guacamole possede son schema,
    credentials-api ne fait que les LIRE via get_guacamole_connection(). C'est ce
    decouplage qui sort les tables du portail de la base Guacamole. Seule
    exception, sur les DONNEES et non le schema : les attributs portail-* que
    credentials-api ecrit lui-meme (migrate_publication_groups)."""
    conn = None
    cur = None
    try:
        conn = get_db_connection()  # base portail (defaut)
        cur = conn.cursor()
        ensure_schema(cur, is_local=True)
        conn.commit()
        logger.info("Schema portail verifie (base pomeguac_portal)")
    except Exception as e:
        logger.error(f"bootstrap_schema: echec sur la base portail ({e})")
    finally:
        if cur:
            cur.close()
        if conn:
            conn.close()
    from config import PORTAL_USER_GROUP
    migrate_publication_groups(PORTAL_USER_GROUP)
    backfill_publication_read()


# ---------------------------------------------------------------------------
# Carnet d'affectations du bastion ephemere (store PORTAIL)
# ---------------------------------------------------------------------------
# Ces helpers remplacent l'ancienne lecture/ecriture de la base Guacamole pour le
# bastion : le Guacamole .90 n'a pas de base JDBC, l'affectation vit ici.

def bastion_assignment_upsert(username, cname, port, host, url, name, variant, mode='admin'):
    """Upsert (sur cname) d'une affectation bastion. cname = conteneur unique.
    On ne touche pas created_at en cas de mise a jour (date de premiere creation).
    mode : 'admin' (defaut, chemin d'affectation admin INCHANGE) ou 'self'
    (self-service, soumis au menage TTL)."""
    conn = None
    cur = None
    try:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO pomeguac_bastion_assignment
                (username, cname, port, host, url, name, variant, mode)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (cname) DO UPDATE SET
                username = EXCLUDED.username,
                port = EXCLUDED.port,
                host = EXCLUDED.host,
                url = EXCLUDED.url,
                name = EXCLUDED.name,
                variant = EXCLUDED.variant,
                mode = EXCLUDED.mode
        """, (username, cname, port, host, url, name, variant, mode))
        conn.commit()
    except Exception:
        if conn:
            conn.rollback()
        raise
    finally:
        if cur:
            cur.close()
        if conn:
            conn.close()


def bastion_assignment_for_user(username):
    """L'affectation la plus recente de l'utilisateur (ou None). Anti-IDOR : le
    launch ne lance QUE l'affectation retournee ici pour l'appelant."""
    conn = None
    cur = None
    try:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("""
            SELECT id, username, cname, port, host, url, name, variant, mode, created_at
            FROM pomeguac_bastion_assignment
            WHERE username = %s
            ORDER BY created_at DESC, id DESC
            LIMIT 1
        """, (username,))
        return cur.fetchone()
    finally:
        if cur:
            cur.close()
        if conn:
            conn.close()


def bastion_assignment_get(cname):
    """Affectation par cname (ou None)."""
    conn = None
    cur = None
    try:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("""
            SELECT id, username, cname, port, host, url, name, variant, mode, created_at
            FROM pomeguac_bastion_assignment
            WHERE cname = %s
        """, (cname,))
        return cur.fetchone()
    finally:
        if cur:
            cur.close()
        if conn:
            conn.close()


def bastion_assignment_delete(cname):
    """Supprime une affectation par cname. Retourne True si une ligne supprimee."""
    conn = None
    cur = None
    try:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("DELETE FROM pomeguac_bastion_assignment WHERE cname = %s", (cname,))
        deleted = cur.rowcount > 0
        conn.commit()
        return deleted
    except Exception:
        if conn:
            conn.rollback()
        raise
    finally:
        if cur:
            cur.close()
        if conn:
            conn.close()


def bastion_assignments_all():
    """Toutes les affectations bastion (vue admin / enrichissement des sessions)."""
    conn = None
    cur = None
    try:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("""
            SELECT id, username, cname, port, host, url, name, variant, mode, created_at
            FROM pomeguac_bastion_assignment
            ORDER BY created_at DESC, id DESC
        """)
        return cur.fetchall()
    finally:
        if cur:
            cur.close()
        if conn:
            conn.close()


def bastion_selfservice_rows():
    """Toutes les affectations SELF-SERVICE (mode='self'). Utilise par le menage
    (reaper) : reconciliation avec les conteneurs vivants + TTL."""
    conn = None
    cur = None
    try:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("""
            SELECT id, username, cname, port, host, url, name, variant, mode, created_at
            FROM pomeguac_bastion_assignment
            WHERE mode = 'self'
            ORDER BY created_at ASC, id ASC
        """)
        return cur.fetchall()
    finally:
        if cur:
            cur.close()
        if conn:
            conn.close()


def bastion_selfservice_count(username=None):
    """Nombre de navigateurs self-service enregistres — tous, ou ceux d'un
    utilisateur si `username` est fourni.

    Le carnet fait foi : une ligne existe tant que le conteneur vit (le reaper la
    purge des qu'il disparait, ou au TTL). C'est la SEULE facon de savoir qu'un
    utilisateur est en session dans le navigateur ephemere : ces sessions vivent
    sur le Guacamole du bastion, en json-auth sans compte admin, donc invisibles a
    `activeConnections` comme a l'historique."""
    conn = None
    cur = None
    try:
        conn = get_db_connection()
        cur = conn.cursor()
        if username:
            cur.execute("""
                SELECT COUNT(*) AS n FROM pomeguac_bastion_assignment
                WHERE mode = 'self' AND LOWER(username) = LOWER(%s)
            """, (username,))
        else:
            cur.execute("SELECT COUNT(*) AS n FROM pomeguac_bastion_assignment WHERE mode = 'self'")
        row = cur.fetchone()
        return int(row['n']) if row else 0
    finally:
        if cur:
            cur.close()
        if conn:
            conn.close()
