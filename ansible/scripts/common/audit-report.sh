#!/bin/bash
# =============================================================================
# AUDIT REPORT - Generateur d'etat des lieux PDF (3 niveaux)
# =============================================================================
# Usage: ./scripts/audit-report.sh [--level 1|2|3|all] [--output-dir DIR]
#
# Niveaux:
#   1 = Resume executif (3-4 pages)
#   2 = Documentation detaillee (10-15 pages)
#   3 = Documentation complete (25+ pages)
#   all = Les 3 documents (defaut)
#
# Prerequis: pandoc, texlive-xetex
# =============================================================================

set -euo pipefail

# --- Configuration ---
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
DATE=$(date +%Y-%m-%d)
DATE_FR=$(date +"%d/%m/%Y")
HOUR=$(date +"%Hh%M")
OUTPUT_DIR="${PROJECT_DIR}/reports/${DATE}"
LEVEL="all"
DOMAIN=""
ENV_FILE="${PROJECT_DIR}/.env"

# --- Couleurs ---
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m'

# --- Parse arguments ---
while [[ $# -gt 0 ]]; do
    case $1 in
        --level) LEVEL="$2"; shift 2 ;;
        --output-dir) OUTPUT_DIR="$2"; shift 2 ;;
        --help|-h)
            echo "Usage: $0 [--level 1|2|3|all] [--output-dir DIR]"
            echo "  1 = Resume executif | 2 = Detaille | 3 = Complet | all = les 3"
            exit 0 ;;
        *) echo "Option inconnue: $1"; exit 1 ;;
    esac
done

mkdir -p "$OUTPUT_DIR"

# =============================================================================
# FONCTIONS DE COLLECTE DE DONNEES
# =============================================================================

load_env() {
    if [ -f "$ENV_FILE" ]; then
        # shellcheck disable=SC1090
        set -a
        source "$ENV_FILE"
        set +a
        DOMAIN="${DOMAIN:-unknown}"
    else
        DOMAIN="unknown"
    fi
}

collect_services() {
    echo -e "${BLUE}[*]${NC} Collecte des services Docker..."
    SERVICES_TABLE=""
    while IFS= read -r line; do
        if [ -n "$line" ]; then
            name=$(echo "$line" | awk '{print $1}')
            status_raw=$(echo "$line" | awk '{$1=""; print $0}' | sed 's/^ //')
            # Extract image
            image=$(docker inspect --format='{{.Config.Image}}' "$name" 2>/dev/null || echo "N/A")
            # Extract uptime
            uptime=$(docker inspect --format='{{.State.StartedAt}}' "$name" 2>/dev/null | cut -dT -f1 || echo "N/A")
            # Health
            health=$(docker inspect --format='{{if .State.Health}}{{.State.Health.Status}}{{else}}no-check{{end}}' "$name" 2>/dev/null || echo "N/A")
            # Simplify status
            if echo "$status_raw" | grep -q "Up"; then
                status="UP"
            else
                status="DOWN"
            fi
            SERVICES_TABLE="${SERVICES_TABLE}| ${name} | ${image} | ${status} | ${health} | ${uptime} |\n"
        fi
    done < <(docker ps --format "{{.Names}} {{.Status}}" 2>/dev/null | sort)
    SERVICES_COUNT=$(docker ps -q 2>/dev/null | wc -l)
    SERVICES_HEALTHY=$(docker ps --filter "health=healthy" -q 2>/dev/null | wc -l)
    SERVICES_DOWN=$(docker ps --filter "status=exited" -q 2>/dev/null | wc -l)
}

collect_networks() {
    echo -e "${BLUE}[*]${NC} Collecte des reseaux Docker..."
    NETWORKS_TABLE=""
    for net in $(docker network ls --format "{{.Name}}" 2>/dev/null | grep -v "^bridge$\|^host$\|^none$" | sort); do
        containers=$(docker network inspect "$net" --format '{{range .Containers}}{{.Name}}, {{end}}' 2>/dev/null | sed 's/, $//')
        driver=$(docker network inspect "$net" --format '{{.Driver}}' 2>/dev/null)
        if [ -z "$containers" ]; then
            containers="(aucun)"
        fi
        NETWORKS_TABLE="${NETWORKS_TABLE}| ${net} | ${driver} | ${containers} |\n"
    done
}

collect_certificates() {
    echo -e "${BLUE}[*]${NC} Collecte des certificats SSL..."
    CERTS_TABLE=""
    for cert_file in /data/certs/*.crt; do
        [ -f "$cert_file" ] || continue
        cn=$(openssl x509 -in "$cert_file" -noout -subject 2>/dev/null | sed 's/.*CN *= *//' || echo "N/A")
        expiry=$(openssl x509 -in "$cert_file" -noout -enddate 2>/dev/null | sed 's/notAfter=//' || echo "N/A")
        issuer=$(openssl x509 -in "$cert_file" -noout -issuer 2>/dev/null | sed 's/.*CN *= *//' || echo "N/A")
        san=$(openssl x509 -in "$cert_file" -noout -ext subjectAltName 2>/dev/null | grep DNS | sed 's/DNS://g; s/,/ /g; s/^[[:space:]]*//' || echo "N/A")
        # Days remaining
        expiry_epoch=$(date -d "$(openssl x509 -in "$cert_file" -noout -enddate 2>/dev/null | sed 's/notAfter=//')" +%s 2>/dev/null || echo 0)
        now_epoch=$(date +%s)
        days_left=$(( (expiry_epoch - now_epoch) / 86400 ))
        basename_cert=$(basename "$cert_file")
        CERTS_TABLE="${CERTS_TABLE}| ${basename_cert} | ${cn} | ${expiry} | ${days_left}j | ${issuer} |\n"
    done
    if [ -z "$CERTS_TABLE" ]; then
        CERTS_TABLE="| (aucun certificat trouve) | - | - | - | - |\n"
    fi
}

collect_disk() {
    echo -e "${BLUE}[*]${NC} Collecte espace disque..."
    DISK_USAGE=$(df -h /data 2>/dev/null | tail -1 | awk '{print $3 " / " $2 " (" $5 " utilise)"}' || echo "N/A")
    DOCKER_DISK=$(docker system df 2>/dev/null || echo "N/A")
    VOLUMES_TABLE=""
    while IFS= read -r line; do
        [ -z "$line" ] && continue
        vol_name=$(echo "$line" | awk '{print $1}')
        vol_size=$(docker system df -v 2>/dev/null | grep "$vol_name" | awk '{print $(NF-1), $NF}' || echo "N/A")
        VOLUMES_TABLE="${VOLUMES_TABLE}| ${vol_name} | ${vol_size} |\n"
    done < <(docker volume ls --format "{{.Name}}" 2>/dev/null | sort)
}

collect_versions() {
    echo -e "${BLUE}[*]${NC} Collecte des versions..."
    VERSIONS_TABLE=""
    while IFS= read -r container; do
        [ -z "$container" ] && continue
        image=$(docker inspect --format='{{.Config.Image}}' "$container" 2>/dev/null || echo "?")
        image_id=$(docker inspect --format='{{.Image}}' "$container" 2>/dev/null | cut -c8-19 || echo "?")
        created=$(docker inspect --format='{{.Created}}' "$container" 2>/dev/null | cut -dT -f1 || echo "?")
        VERSIONS_TABLE="${VERSIONS_TABLE}| ${container} | ${image} | ${image_id} | ${created} |\n"
    done < <(docker ps --format "{{.Names}}" 2>/dev/null | sort)
}

collect_git() {
    echo -e "${BLUE}[*]${NC} Collecte historique Git..."
    GIT_BRANCH=$(cd "$PROJECT_DIR" && git rev-parse --abbrev-ref HEAD 2>/dev/null || echo "N/A")
    GIT_COMMIT=$(cd "$PROJECT_DIR" && git rev-parse --short HEAD 2>/dev/null || echo "N/A")
    GIT_LOG=""
    while IFS= read -r line; do
        GIT_LOG="${GIT_LOG}${line}\n"
    done < <(cd "$PROJECT_DIR" && git log --oneline -30 2>/dev/null || echo "N/A")
    GIT_CONTRIBUTORS=$(cd "$PROJECT_DIR" && git log --format='%aN' | sort -u 2>/dev/null || echo "N/A")
    GIT_TOTAL_COMMITS=$(cd "$PROJECT_DIR" && git rev-list --count HEAD 2>/dev/null || echo "N/A")
    GIT_FIRST_COMMIT=$(cd "$PROJECT_DIR" && git log --reverse --format='%ai' | head -1 2>/dev/null || echo "N/A")
}

collect_deploy_flags() {
    echo -e "${BLUE}[*]${NC} Collecte flags de deploiement..."
    DEPLOY_FLAGS_TABLE=""
    if [ -f "$ENV_FILE" ]; then
        while IFS='=' read -r key value; do
            if [[ "$key" == DEPLOY_* ]]; then
                module=$(echo "$key" | sed 's/DEPLOY_//' | tr '[:upper:]' '[:lower:]')
                state="$value"
                if [ "$state" = "true" ]; then
                    icon="Actif"
                else
                    icon="Inactif"
                fi
                DEPLOY_FLAGS_TABLE="${DEPLOY_FLAGS_TABLE}| ${module} | ${state} | ${icon} |\n"
            fi
        done < <(grep "^DEPLOY_" "$ENV_FILE" 2>/dev/null || true)
    fi
}

collect_env_variables() {
    echo -e "${BLUE}[*]${NC} Collecte variables d'environnement (masquees)..."
    ENV_VARS_TABLE=""
    if [ -f "$ENV_FILE" ]; then
        while IFS= read -r line; do
            # Skip comments and empty lines
            [[ "$line" =~ ^#.*$ ]] && continue
            [[ -z "$line" ]] && continue
            key=$(echo "$line" | cut -d= -f1)
            value=$(echo "$line" | cut -d= -f2-)
            # Mask secrets
            if echo "$key" | grep -qiE "secret|password|token|key|admin_password"; then
                if [ -n "$value" ]; then
                    masked="****$(echo "$value" | tail -c 5)"
                else
                    masked="(vide)"
                fi
            else
                masked="$value"
            fi
            ENV_VARS_TABLE="${ENV_VARS_TABLE}| ${key} | ${masked} |\n"
        done < <(grep -v "^#\|^$" "$ENV_FILE" 2>/dev/null | sort || true)
    fi
}

collect_templates() {
    echo -e "${BLUE}[*]${NC} Collecte templates..."
    TEMPLATES_TABLE=""
    while IFS= read -r tpl; do
        [ -z "$tpl" ] && continue
        rel_path=$(echo "$tpl" | sed "s|${PROJECT_DIR}/||")
        generated=$(echo "$tpl" | sed 's/\.template$//')
        gen_rel=$(echo "$generated" | sed "s|${PROJECT_DIR}/||")
        if [ -f "$generated" ]; then
            gen_status="Genere"
        else
            gen_status="Non genere"
        fi
        TEMPLATES_TABLE="${TEMPLATES_TABLE}| ${rel_path} | ${gen_rel} | ${gen_status} |\n"
    done < <(find "$PROJECT_DIR" -name "*.template" -type f 2>/dev/null | sort)
}

collect_ports() {
    echo -e "${BLUE}[*]${NC} Collecte ports exposes..."
    PORTS_TABLE=""
    while IFS= read -r line; do
        [ -z "$line" ] && continue
        name=$(echo "$line" | awk '{print $1}')
        ports=$(echo "$line" | awk '{$1=""; print $0}' | sed 's/^ //')
        [ -z "$ports" ] && ports="(aucun)"
        PORTS_TABLE="${PORTS_TABLE}| ${name} | ${ports} |\n"
    done < <(docker ps --format "{{.Names}} {{.Ports}}" 2>/dev/null | sort)
}

collect_system() {
    echo -e "${BLUE}[*]${NC} Collecte infos systeme..."
    SYS_HOSTNAME=$(hostname 2>/dev/null || echo "N/A")
    SYS_OS=$(cat /etc/os-release 2>/dev/null | grep "PRETTY_NAME" | cut -d'"' -f2 || echo "N/A")
    SYS_KERNEL=$(uname -r 2>/dev/null || echo "N/A")
    SYS_DOCKER=$(docker --version 2>/dev/null || echo "N/A")
    SYS_COMPOSE=$(docker compose version 2>/dev/null || echo "N/A")
    SYS_CPU=$(nproc 2>/dev/null || echo "N/A")
    SYS_RAM=$(free -h 2>/dev/null | awk '/^Mem:/{print $2}' || echo "N/A")
    SYS_RAM_USED=$(free -h 2>/dev/null | awk '/^Mem:/{print $3 " / " $2}' || echo "N/A")
    SYS_UPTIME=$(uptime -p 2>/dev/null || echo "N/A")
}

collect_keycloak_info() {
    echo -e "${BLUE}[*]${NC} Collecte infos Keycloak..."
    KC_ISSUER="${KEYCLOAK_ISSUER:-N/A}"
    KC_REALM="${KEYCLOAK_REALM:-N/A}"
    # Test connectivity
    KC_STATUS="Injoignable"
    if [ "$KC_ISSUER" != "N/A" ]; then
        if curl -sk "${KC_ISSUER}/.well-known/openid-configuration" >/dev/null 2>&1; then
            KC_STATUS="Accessible"
        fi
    fi
}

# =============================================================================
# GENERATION NIVEAU 1 : RESUME EXECUTIF
# =============================================================================

generate_level1() {
    echo -e "${GREEN}[+]${NC} Generation du resume executif..."
    local file="${OUTPUT_DIR}/01-resume-executif.md"
    cat > "$file" << MARKDOWN
---
title: "Portail Securise - Resume Executif"
subtitle: "Etat des lieux de l'infrastructure"
date: "${DATE_FR}"
author: "Audit automatise"
geometry: "margin=2.5cm"
fontsize: 11pt
toc: false
header-includes:
  - \\usepackage{fancyhdr}
  - \\pagestyle{fancy}
  - \\fancyhead[L]{Portail Securise}
  - \\fancyhead[R]{Resume Executif}
  - \\fancyfoot[C]{\\thepage}
  - \\fancyfoot[L]{${DATE_FR}}
  - \\fancyfoot[R]{Confidentiel}
---

# Resume Executif

**Date** : ${DATE_FR} a ${HOUR}
**Domaine** : ${DOMAIN}
**Branche Git** : ${GIT_BRANCH} (${GIT_COMMIT})

---

## 1. Principe

Le **Portail Securise** est une plateforme d'authentification centralisee deployee via Docker Compose.
Elle fournit un point d'entree unique SSO (Single Sign-On) pour l'ensemble des applications
internes, avec segmentation reseau et bastion d'acces distant.

**Architecture cle** :

- **Authentification** : oauth2-proxy + Keycloak (OIDC) avec MFA
- **Reverse Proxy** : nginx multi-applications avec SSL/TLS
- **Bastion** : Apache Guacamole pour acces RDP/SSH/VNC
- **Deploiement** : Infrastructure-as-Code via Ansible + docker compose

## 2. Fonctionnalites

| Fonctionnalite | Description | Etat |
|-----------------|-------------|------|
| SSO Centralise | Authentification unique via Keycloak OIDC | Operationnel |
| Portail Web | Interface de navigation vers les applications | Operationnel |
| Bastion RDP/SSH | Acces distant via Guacamole (OIDC natif) | Operationnel |
| Gestion Credentials | Stockage securise des mots de passe RDP (AES-256) | Operationnel |
| Partage Fichiers | LinShare avec authentification OIDC | $([ "${DEPLOY_LINSHARE:-false}" = "true" ] && echo "Operationnel" || echo "Disponible") |
| Coffre-fort | Vaultwarden/OIDCWarden avec SSO | $([ "${DEPLOY_VAULTWARDEN:-false}" = "true" ] && echo "Operationnel" || echo "Disponible") |
| VPN Mesh | Headscale (control plane Tailscale) | $([ "${DEPLOY_HEADSCALE:-false}" = "true" ] && echo "Operationnel" || echo "Disponible") |
| Wiki | BookStack avec auth oauth2-proxy | $([ "${DEPLOY_BOOKSTACK:-false}" = "true" ] && echo "Operationnel" || echo "Disponible") |
| MFA | RADIUS via ManageEngine | Pret (config Keycloak) |
| Apps distantes | Proxy nginx vers hotes distants (GLPI, Zabbix...) | Pret (templates) |

## 3. Etat de l'Infrastructure

### Services deployes : ${SERVICES_COUNT} conteneurs actifs

| Indicateur | Valeur |
|------------|--------|
| Conteneurs actifs | ${SERVICES_COUNT} |
| Conteneurs sains (healthy) | ${SERVICES_HEALTHY} |
| Conteneurs arretes | ${SERVICES_DOWN} |
| Espace disque /data | ${DISK_USAGE} |
| Keycloak | ${KC_STATUS} |

### Modules actifs

$(echo -e "$DEPLOY_FLAGS_TABLE" | sed '/^$/d' | while IFS='|' read -r _ module value state _; do
    module=$(echo "$module" | xargs)
    state=$(echo "$state" | xargs)
    [ -n "$module" ] && echo "- **${module}** : ${state}"
done)

## 4. Roadmap et Evolution

### Court terme (en cours)

- Amelioration gestion credentials multi-connexions
- Gestion des sessions oauth2-proxy expirees
- Integration MSS (conformite ANSSI)

### Moyen terme (planifie)

- Deploiement Headscale VPN mesh pour acces distant
- Integration GLPI/Zabbix via reverse proxy
- Monitoring centralise avec alertes
- BookStack pour documentation interne

### Long terme (vision)

- Haute disponibilite (multi-noeuds)
- Backup automatise et PRA
- Integration SIEM pour audit de securite
- Automatisation provisioning utilisateurs (SCIM)

---

*Document genere automatiquement le ${DATE_FR} a ${HOUR}*
MARKDOWN
    echo -e "${GREEN}[+]${NC} Fichier: $file"
}

# =============================================================================
# GENERATION NIVEAU 2 : DOCUMENTATION DETAILLEE
# =============================================================================

generate_level2() {
    echo -e "${GREEN}[+]${NC} Generation de la documentation detaillee..."
    local file="${OUTPUT_DIR}/02-documentation-detaillee.md"
    cat > "$file" << MARKDOWN
---
title: "Portail Securise - Documentation Detaillee"
subtitle: "Architecture, Services et Configuration"
date: "${DATE_FR}"
author: "Audit automatise"
geometry: "margin=2cm"
fontsize: 10pt
toc: true
toc-depth: 3
header-includes:
  - \\usepackage{fancyhdr}
  - \\usepackage{longtable}
  - \\usepackage{booktabs}
  - \\pagestyle{fancy}
  - \\fancyhead[L]{Portail Securise}
  - \\fancyhead[R]{Documentation Detaillee}
  - \\fancyfoot[C]{\\thepage}
  - \\fancyfoot[L]{${DATE_FR}}
  - \\fancyfoot[R]{Confidentiel}
---

# Documentation Detaillee

**Date** : ${DATE_FR} a ${HOUR} | **Domaine** : ${DOMAIN} | **Commit** : ${GIT_COMMIT}

---

## 1. Architecture Generale

### 1.1 Principe

Le Portail Securise implemente une architecture de securite en couches :

1. **Couche Authentification** : oauth2-proxy + Keycloak OIDC + MFA RADIUS
2. **Couche Reverse Proxy** : nginx avec SSL/TLS et routage multi-applications
3. **Couche Applications** : Services metier isoles par reseaux Docker
4. **Couche Bastion** : Guacamole pour acces controle aux ressources internes

### 1.2 Flux d'authentification

\`\`\`
Utilisateur --> nginx (443/SSL) --> oauth2-proxy --> Keycloak OIDC --> MFA
                    |                                      |
                    +--> Applications (headers X-Forwarded-*)
                    |
                    +--> Guacamole (OIDC natif, pas oauth2-proxy)
                    +--> LinShare (OIDC natif)
                    +--> Vaultwarden (OIDC natif)
\`\`\`

### 1.3 Segmentation Reseau Cible

| VLAN | Role | Services |
|------|------|----------|
| VLAN-A (DMZ) | Point d'entree | oauth2-proxy, nginx, Headscale |
| VLAN-B (Auth) | Authentification | Keycloak, RADIUS MFA |
| VLAN-C (Monitoring) | Supervision | Zabbix, Grafana |
| VLAN-D (Apps) | Applications | Guacamole, GLPI, Intranet |
| VLAN-E (Infra) | Production | vCenter, serveurs |
| VLAN-F (Admin) | Administration | Postes dedies |

---

## 2. Systeme Hote

| Parametre | Valeur |
|-----------|--------|
| Hostname | ${SYS_HOSTNAME} |
| OS | ${SYS_OS} |
| Kernel | ${SYS_KERNEL} |
| CPU | ${SYS_CPU} coeurs |
| RAM | ${SYS_RAM_USED} |
| Uptime | ${SYS_UPTIME} |
| Docker | ${SYS_DOCKER} |
| Docker Compose | ${SYS_COMPOSE} |
| Espace /data | ${DISK_USAGE} |

---

## 3. Services Deployes

### 3.1 Vue d'ensemble

**${SERVICES_COUNT} conteneurs actifs** dont ${SERVICES_HEALTHY} avec health check OK.

| Conteneur | Image | Statut | Health | Demarre |
|-----------|-------|--------|--------|---------|
$(echo -e "$SERVICES_TABLE")

### 3.2 Flags de deploiement

| Module | Active | Etat |
|--------|--------|------|
$(echo -e "$DEPLOY_FLAGS_TABLE")

### 3.3 Ports exposes

| Conteneur | Ports |
|-----------|-------|
$(echo -e "$PORTS_TABLE")

---

## 4. Reseaux Docker

| Reseau | Driver | Conteneurs |
|--------|--------|------------|
$(echo -e "$NETWORKS_TABLE")

---

## 5. Certificats SSL

| Fichier | CN | Expiration | Jours restants | Emetteur |
|---------|----|-----------:|----------------|----------|
$(echo -e "$CERTS_TABLE")

---

## 6. Authentification

### 6.1 Keycloak

| Parametre | Valeur |
|-----------|--------|
| Issuer | ${KC_ISSUER} |
| Realm | ${KC_REALM} |
| Statut | ${KC_STATUS} |

### 6.2 Mode d'authentification par application

| Application | Mode Auth | Client OIDC | Specificites |
|-------------|-----------|-------------|--------------|
| Portail | oauth2-proxy | oauth2-proxy | Headers X-Forwarded-User |
| Guacamole | OIDC natif | guacamole | Client public, PKCE |
| LinShare | OIDC natif | linshare | Confidential, domain_discriminator |
| Vaultwarden | OIDC natif | vaultwarden | OIDCWarden, role+org mapping |
| Headscale | OIDC natif | headscale | Clients VPN |
| Headplane UI | oauth2-proxy + OIDC | headplane | Double auth |
| Apps distantes | oauth2-proxy | oauth2-proxy | auth_request nginx |

### 6.3 Groupes

| Groupe | Role | Acces |
|--------|------|-------|
| ${ADMIN_GROUP:-example-admin-portail} | Super admins | Tous les services |
| ${USER_GROUP:-example-user-portail} | Utilisateurs portail | Services metier |
| example-admin-[app] / example-user-[app] | Par application | Cf matrice GROUPES-ACL.md |

---

## 7. Modules Detailles

### 7.1 oauth2-proxy + nginx

- **Image** : oauth2-proxy v${OAUTH2_PROXY_VERSION:-7.6.0}
- **Role** : Point d'entree SSO, reverse proxy multi-apps
- **Session** : Redis (evite cookies >4KB)
- **Scopes** : openid email profile groups roles
- **Cookie** : 8h expiration, 1h refresh, SameSite=Lax

### 7.2 Guacamole (Bastion)

- **Version** : ${GUACAMOLE_VERSION:-1.6.0}
- **Auth** : OIDC natif (extension guacamole-auth-sso-openid)
- **guacd** : network_mode host (acces LAN pour RDP/SSH/VNC)
- **DB** : PostgreSQL ${POSTGRES_VERSION:-15-alpine}
- **Drive** : Lecteurs reseau par utilisateur (/data/guacamole/drive/)
- **Scripts** : manage-connections.sh, purge-drive.sh (cron 16h)

### 7.3 Credentials API

- **Stack** : Flask + SQLite chiffre (AES-256)
- **Auth** : Header X-Forwarded-User via oauth2-proxy
- **Isolation** : Chaque utilisateur ne voit que ses credentials
- **Expiration** : ${CREDENTIALS_EXPIRY_HOURS:-8}h

### 7.4 LinShare (si deploye)

- **Version** : ${LINSHARE_VERSION:-6.0}
- **Auth** : OIDC avec domain_discriminator Keycloak
- **Taille max** : ${LINSHARE_MAX_FILE_SIZE:-104857600} octets
- **Services** : backend, ui-user, ui-admin, postgres, mongodb, clamav, thumbnail

### 7.5 Vaultwarden (si deploye)

- **Image** : OIDCWarden ${OIDCWARDEN_VERSION:-latest}
- **Auth** : OIDC avec role mapping et org mapping
- **SSO-only** : ${OIDCWARDEN_SSO_ONLY:-false}
- **Inscriptions** : ${VAULTWARDEN_SIGNUPS_ALLOWED:-false}

### 7.6 Headscale (si deploye)

- **Version** : ${HEADSCALE_VERSION:-0.27.1}
- **UI** : Headplane
- **ACLs** : Mode database (editable via Headplane)
- **OIDC** : Triple (oauth2-proxy + Headplane + Headscale clients)

---

## 8. Deploiement

### 8.1 Point d'entree

\`\`\`bash
ansible-playbook ansible/deploy.yml       # Deploiement complet
ansible-playbook ansible/deploy.yml --tags haproxy  # Module specifique
ansible-playbook ansible/manage.yml --tags destroy_all  # Reset complet
ansible-playbook ansible/manage.yml --tags info     # Etat des services
ansible-playbook ansible/manage.yml --tags status   # Statut rapide
\`\`\`

### 8.2 Workflow de configuration

\`\`\`
group_vars (variables) --> Ansible --> Jinja2 templates --> docker compose up
\`\`\`

### 8.3 Validation

\`\`\`bash
ansible-playbook ansible/manage.yml --tags destroy_all  # Reset
ansible-playbook ansible/deploy.yml                     # Rebuild from-scratch
\`\`\`

---

## 9. Historique Recent

### 10 derniers commits

\`\`\`
$(cd "$PROJECT_DIR" && git log --oneline -10 2>/dev/null || echo "N/A")
\`\`\`

---

*Document genere automatiquement le ${DATE_FR} a ${HOUR}*
MARKDOWN
    echo -e "${GREEN}[+]${NC} Fichier: $file"
}

# =============================================================================
# GENERATION NIVEAU 3 : DOCUMENTATION COMPLETE
# =============================================================================

generate_level3() {
    echo -e "${GREEN}[+]${NC} Generation de la documentation complete..."
    local file="${OUTPUT_DIR}/03-documentation-complete.md"
    cat > "$file" << 'MARKDOWN_HEADER'
---
title: "Portail Securise - Documentation Complete"
subtitle: "Audit detaille de l'infrastructure"
MARKDOWN_HEADER
    cat >> "$file" << MARKDOWN_META
date: "${DATE_FR}"
author: "Audit automatise"
geometry: "margin=1.8cm"
fontsize: 9pt
toc: true
toc-depth: 4
header-includes:
  - \\usepackage{fancyhdr}
  - \\usepackage{longtable}
  - \\usepackage{booktabs}
  - \\pagestyle{fancy}
  - \\fancyhead[L]{Portail Securise}
  - \\fancyhead[R]{Documentation Complete}
  - \\fancyfoot[C]{\\thepage}
  - \\fancyfoot[L]{${DATE_FR}}
  - \\fancyfoot[R]{Confidentiel}
---
MARKDOWN_META

    cat >> "$file" << MARKDOWN_BODY

# Documentation Complete - Audit Infrastructure

**Date** : ${DATE_FR} a ${HOUR} | **Domaine** : ${DOMAIN} | **Commit** : ${GIT_BRANCH}/${GIT_COMMIT}

---

## Partie I - Synthese

### 1.1 Principe du Portail Securise

Le Portail Securise est une solution d'authentification centralisee basee sur des composants open source,
deployee via Docker Compose avec un workflow Infrastructure-as-Code.

**Objectifs** :

- Authentification unique (SSO) pour toutes les applications internes
- Segmentation reseau avec isolation par VLANs
- Acces distant securise via bastion Guacamole
- MFA obligatoire via RADIUS
- Tracabilite complete des acces

### 1.2 Etat Global

| Indicateur | Valeur |
|------------|--------|
| Conteneurs actifs | ${SERVICES_COUNT} |
| Conteneurs sains | ${SERVICES_HEALTHY} |
| Conteneurs arretes | ${SERVICES_DOWN} |
| Espace /data | ${DISK_USAGE} |
| Keycloak | ${KC_STATUS} (${KC_ISSUER}) |
| Branche Git | ${GIT_BRANCH} |
| Dernier commit | ${GIT_COMMIT} |
| Total commits | ${GIT_TOTAL_COMMITS} |
| Premier commit | ${GIT_FIRST_COMMIT} |

---

## Partie II - Systeme et Infrastructure

### 2.1 Systeme Hote

| Parametre | Valeur |
|-----------|--------|
| Hostname | ${SYS_HOSTNAME} |
| OS | ${SYS_OS} |
| Kernel | ${SYS_KERNEL} |
| CPU | ${SYS_CPU} coeurs |
| RAM | ${SYS_RAM_USED} |
| Uptime | ${SYS_UPTIME} |

### 2.2 Docker

| Parametre | Valeur |
|-----------|--------|
| Docker Engine | ${SYS_DOCKER} |
| Docker Compose | ${SYS_COMPOSE} |

#### Utilisation Docker

\`\`\`
${DOCKER_DISK}
\`\`\`

### 2.3 Espace Disque

| Point de montage | Utilisation |
|-----------------|-------------|
| /data | ${DISK_USAGE} |

---

## Partie III - Services Deployes

### 3.1 Conteneurs en cours d'execution

| Conteneur | Image | Statut | Health | Demarre |
|-----------|-------|--------|--------|---------|
$(echo -e "$SERVICES_TABLE")

### 3.2 Modules et activation

| Module | Active | Etat |
|--------|--------|------|
$(echo -e "$DEPLOY_FLAGS_TABLE")

### 3.3 Versions des images

| Conteneur | Image | ID Image | Creation |
|-----------|-------|----------|----------|
$(echo -e "$VERSIONS_TABLE")

### 3.4 Ports exposes sur l'hote

| Conteneur | Ports |
|-----------|-------|
$(echo -e "$PORTS_TABLE")

---

## Partie IV - Reseau

### 4.1 Reseaux Docker

| Reseau | Driver | Conteneurs connectes |
|--------|--------|---------------------|
$(echo -e "$NETWORKS_TABLE")

### 4.2 Architecture Reseau Cible

| VLAN | Role | Services |
|------|------|----------|
| VLAN-A (DMZ) | Point d'entree | oauth2-proxy, nginx, Headscale |
| VLAN-B (Auth) | Authentification | Keycloak, RADIUS MFA |
| VLAN-C (Monitoring) | Supervision | Zabbix, Grafana |
| VLAN-D (Apps) | Applications | Guacamole, GLPI, Intranet |
| VLAN-E (Infra) | Production | vCenter, serveurs |
| VLAN-F (Admin) | Administration | Postes dedies |

### 4.3 Flux Reseau

| Source | Destination | Port | Usage |
|--------|-------------|------|-------|
| Internet | Kemp LM | 443 | HTTPS entrant |
| Kemp | nginx-apps | 443 | Reverse proxy |
| nginx-apps | oauth2-proxy | 4180 | Auth request |
| oauth2-proxy | Keycloak | 8080 | OIDC |
| nginx-apps | Guacamole | 8080 | Bastion |
| nginx-apps | LinShare | 8080 | Partage fichiers |
| nginx-apps | Vaultwarden | 80 | Coffre-fort |
| guacd | LAN | RDP/SSH/VNC | Acces machines |

---

## Partie V - Securite

### 5.1 Certificats SSL

| Fichier | CN | Expiration | Jours restants | Emetteur |
|---------|----|-----------:|----------------|----------|
$(echo -e "$CERTS_TABLE")

### 5.2 Authentification OIDC

| Parametre | Valeur |
|-----------|--------|
| Provider | Keycloak |
| Issuer | ${KC_ISSUER} |
| Realm | ${KC_REALM} |
| Statut | ${KC_STATUS} |

#### Clients OIDC

| Client | Type | Application | Specificites |
|--------|------|-------------|--------------|
| oauth2-proxy | Confidential | Portail, apps nginx | Headers X-Forwarded-* |
| guacamole | Public | Bastion | PKCE, pas de secret |
| linshare | Confidential | Partage fichiers | domain_discriminator, PKCE S256 |
| vaultwarden | Confidential | Coffre-fort | Role mapping + org mapping |
| headscale | Confidential | Clients VPN | OIDC callback |
| headplane | Confidential | UI Headscale | Double auth |

### 5.3 Groupes et Autorisations

| Groupe | Role | Services accessibles |
|--------|------|---------------------|
| ${ADMIN_GROUP:-example-admin-portail} | Super admins | Tous les services |
| ${USER_GROUP:-example-user-portail} | Utilisateurs portail | Services metier |
| example-admin-[app] / example-user-[app] | Par application | Cf matrice GROUPES-ACL.md |

### 5.4 Chiffrement

| Composant | Methode |
|-----------|---------|
| TLS | TLSv1.2 + TLSv1.3 (nginx) |
| Credentials API | AES-256 (cle dans .env) |
| Sessions oauth2-proxy | Redis + cookie chiffre |
| Vaultwarden | Chiffrement natif Bitwarden |

---

## Partie VI - Configuration Detaillee

### 6.1 Templates de Configuration

| Template Source | Fichier Genere | Etat |
|----------------|----------------|------|
$(echo -e "$TEMPLATES_TABLE")

### 6.2 Variables d'Environnement

*Les secrets sont masques (seuls les 4 derniers caracteres sont visibles).*

| Variable | Valeur |
|----------|--------|
$(echo -e "$ENV_VARS_TABLE")

---

## Partie VII - Structure du Projet

### 7.1 Arborescence

\`\`\`
$(cd "$PROJECT_DIR" && find . -maxdepth 2 -type f \( -name "docker-compose*.yml" -o -name "*.template" -o -name "deploy.sh" -o -name ".env.example" \) | sort | sed 's|^./||')
\`\`\`

### 7.2 Scripts Disponibles

| Script | Description |
|--------|-------------|
$(ls "$PROJECT_DIR/scripts/"*.sh 2>/dev/null | while read -r f; do
    name=$(basename "$f")
    desc=$(head -5 "$f" | grep -m1 "^#" | sed 's/^#[[:space:]]*//' || echo "-")
    echo "| ${name} | ${desc} |"
done)

### 7.3 Documentation Existante

| Fichier | Taille |
|---------|--------|
$(find "$PROJECT_DIR/docs" -name "*.md" -type f 2>/dev/null | sort | while read -r f; do
    name=$(basename "$f")
    size=$(wc -c < "$f" | awk '{printf "%.1f KB", $1/1024}')
    echo "| ${name} | ${size} |"
done)

---

## Partie VIII - Historique Git

### 8.1 Statistiques

| Indicateur | Valeur |
|------------|--------|
| Branche | ${GIT_BRANCH} |
| Dernier commit | ${GIT_COMMIT} |
| Total commits | ${GIT_TOTAL_COMMITS} |
| Premier commit | ${GIT_FIRST_COMMIT} |

### 8.2 Contributeurs

\`\`\`
${GIT_CONTRIBUTORS}
\`\`\`

### 8.3 Historique (30 derniers commits)

\`\`\`
$(echo -e "$GIT_LOG")
\`\`\`

---

## Partie IX - Problemes Connus et Recommandations

### 9.1 Problemes Connus

| Probleme | Impact | Contournement |
|----------|--------|---------------|
| OIDC groups Headscale | Groupes Keycloak inutilisables dans ACLs | Groupes manuels dans Headscale |
| guacd network_mode host | Isolation reduite du daemon Guacamole | Firewall hote |
| LinShare domain_discriminator | Mapper Keycloak obligatoire | Script configure-linshare-oidc.sh |
| Certificats auto-signes (POC) | Erreurs PKIX si CA non distribue | Ansible (sportal_certs) copie wildcard comme ca.crt |

### 9.2 Recommandations

| Priorite | Recommandation |
|----------|----------------|
| Haute | Mettre en place des certificats Let's Encrypt ou PKI interne |
| Haute | Configurer les backups automatises (/data, PostgreSQL, volumes) |
| Haute | Activer MFA RADIUS sur Keycloak |
| Moyenne | Deployer Headscale pour acces VPN securise |
| Moyenne | Integrer monitoring Zabbix avec alertes |
| Moyenne | Mettre en place un PRA (Plan de Reprise d'Activite) |
| Basse | Migrer vers Kubernetes pour haute disponibilite |
| Basse | Implementer SCIM pour provisioning automatique |

---

*Document genere automatiquement le ${DATE_FR} a ${HOUR}*
*Commit: ${GIT_BRANCH}/${GIT_COMMIT} | Total: ${GIT_TOTAL_COMMITS} commits*
MARKDOWN_BODY
    echo -e "${GREEN}[+]${NC} Fichier: $file"
}

# =============================================================================
# CONVERSION MARKDOWN -> PDF
# =============================================================================

convert_to_pdf() {
    local md_file="$1"
    local pdf_file="${md_file%.md}.pdf"
    local basename_file=$(basename "$md_file")

    echo -e "${BLUE}[*]${NC} Conversion ${basename_file} -> PDF..."

    if ! pandoc "$md_file" \
        -o "$pdf_file" \
        --pdf-engine=xelatex \
        --variable=mainfont:"DejaVu Sans" \
        --variable=monofont:"DejaVu Sans Mono" \
        -V colorlinks=true \
        -V linkcolor=blue \
        -V urlcolor=blue \
        2>/dev/null; then
        # Fallback sans polices specifiques
        echo -e "${YELLOW}[!]${NC} Fallback sans polices DejaVu..."
        pandoc "$md_file" \
            -o "$pdf_file" \
            --pdf-engine=pdflatex \
            -V colorlinks=true \
            -V linkcolor=blue \
            -V urlcolor=blue \
            2>&1 || {
            echo -e "${RED}[-]${NC} Erreur conversion PDF pour ${basename_file}"
            return 1
        }
    fi

    local size=$(du -h "$pdf_file" | awk '{print $1}')
    local pages=$(pdfinfo "$pdf_file" 2>/dev/null | grep Pages | awk '{print $2}' || echo "?")
    echo -e "${GREEN}[+]${NC} PDF genere: ${pdf_file} (${size}, ${pages} pages)"
}

# =============================================================================
# MAIN
# =============================================================================

echo ""
echo "========================================"
echo "  AUDIT REPORT - Portail Securise"
echo "  ${DATE_FR} ${HOUR}"
echo "========================================"
echo ""

# Charger .env
load_env

# Collecter les donnees
collect_system
collect_services
collect_networks
collect_certificates
collect_disk
collect_versions
collect_git
collect_deploy_flags
collect_keycloak_info

# Generer selon le niveau demande
case "$LEVEL" in
    1)
        generate_level1
        convert_to_pdf "${OUTPUT_DIR}/01-resume-executif.md"
        ;;
    2)
        collect_ports
        generate_level2
        convert_to_pdf "${OUTPUT_DIR}/02-documentation-detaillee.md"
        ;;
    3)
        collect_ports
        collect_env_variables
        collect_templates
        generate_level3
        convert_to_pdf "${OUTPUT_DIR}/03-documentation-complete.md"
        ;;
    all)
        collect_ports
        collect_env_variables
        collect_templates
        generate_level1
        generate_level2
        generate_level3
        # Convert all
        for md in "${OUTPUT_DIR}/"*.md; do
            convert_to_pdf "$md"
        done
        ;;
    *)
        echo -e "${RED}Niveau invalide: $LEVEL (utiliser 1, 2, 3 ou all)${NC}"
        exit 1
        ;;
esac

echo ""
echo "========================================"
echo "  Rapports generes dans: ${OUTPUT_DIR}"
echo "========================================"
ls -lh "${OUTPUT_DIR}/"*.pdf 2>/dev/null || echo "(aucun PDF genere)"
echo ""
