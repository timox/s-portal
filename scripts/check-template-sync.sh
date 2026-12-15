#!/usr/bin/env bash
# =============================================================================
# check-template-sync.sh
# Vérifie deux types de synchronisation :
#   1. Variables .template (envsubst) ↔ .j2 (ansible-toolbox)
#   2. Variables .template ↔ whitelist envsubst de deploy.sh
#      (détecte les variables qui seraient substituées par vide silencieusement)
#
# Usage:
#   ./scripts/check-template-sync.sh [OPTIONS]
#
# Options:
#   --ansible-dir PATH   Chemin vers ansible-toolbox (défaut: ../ansible-toolbox)
#   --module MODULE      Vérifier un seul module (ex: guacamole, linshare)
#   --fix-hint           Afficher des suggestions de correction
#   --quiet              Afficher seulement les erreurs
#   --skip-ansible       Vérifier uniquement la whitelist envsubst (sans ansible-toolbox)
#   --skip-envsubst      Vérifier uniquement la synchronisation Ansible
#   --help               Afficher cette aide
#
# Codes de sortie:
#   0  Tout est synchronisé
#   1  Des divergences ont été détectées
# =============================================================================

set -euo pipefail

# ---------------------------------------------------------------------------
# Couleurs et helpers
# ---------------------------------------------------------------------------
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
CYAN='\033[0;36m'
BOLD='\033[1m'
NC='\033[0m'

ok()   { echo -e "${GREEN}✓${NC} $*"; }
warn() { echo -e "${YELLOW}⚠${NC}  $*"; }
err()  { echo -e "${RED}✗${NC} $*"; }
info() { [[ "${QUIET:-0}" == "1" ]] || echo -e "${BLUE}ℹ${NC} $*"; }
header() { [[ "${QUIET:-0}" == "1" ]] || echo -e "\n${BOLD}${CYAN}$*${NC}"; }

# ---------------------------------------------------------------------------
# Valeurs par défaut
# ---------------------------------------------------------------------------
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
PROD_DIR="${REPO_DIR}/environments/prod"
ANSIBLE_DIR="${REPO_DIR}/../ansible-toolbox"
FILTER_MODULE=""
FIX_HINT=0
QUIET=0
SKIP_ANSIBLE=0
SKIP_ENVSUBST=0
ERRORS=0
WARNINGS=0

# ---------------------------------------------------------------------------
# Parsing des arguments
# ---------------------------------------------------------------------------
while [[ $# -gt 0 ]]; do
    case "$1" in
        --ansible-dir) ANSIBLE_DIR="$2"; shift 2 ;;
        --module)      FILTER_MODULE="$2"; shift 2 ;;
        --fix-hint)       FIX_HINT=1; shift ;;
        --quiet)          QUIET=1; shift ;;
        --skip-ansible)   SKIP_ANSIBLE=1; shift ;;
        --skip-envsubst)  SKIP_ENVSUBST=1; shift ;;
        --help)
            sed -n '3,20p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
            exit 0
            ;;
        *) echo "Option inconnue: $1"; exit 1 ;;
    esac
done

ROLES_DIR="${ANSIBLE_DIR}/roles"

# ---------------------------------------------------------------------------
# Vérifications préalables
# ---------------------------------------------------------------------------
if [[ ! -d "${PROD_DIR}" ]]; then
    err "Dossier introuvable: ${PROD_DIR}"
    exit 1
fi

if [[ ! -d "${ROLES_DIR}" ]]; then
    err "Dossier ansible-toolbox introuvable: ${ROLES_DIR}"
    err "Utilisez --ansible-dir pour spécifier le chemin"
    exit 1
fi

# ---------------------------------------------------------------------------
# Mapping des paires template → j2
# Format: "chemin_template_relatif|role_ansible|chemin_j2_dans_role"
# Chemins relatifs à environments/prod/ et roles/ respectivement
# ---------------------------------------------------------------------------
declare -a TEMPLATE_PAIRS=(
    "guacamole/guacamole.properties.template|guacamole|templates/guacamole.properties.j2"
    "headscale/config.yaml.template|headscale|templates/config.yaml.j2"
    "headscale/headplane.yaml.template|headscale|templates/headplane.yaml.j2"
    "linshare/config/linshare.properties.template|linshare|templates/linshare.properties.j2"
    "linshare/config/config.js.template|linshare|templates/config.js.j2"
    "linshare/config/config-admin.js.template|linshare|templates/config-admin.js.j2"
    "oauth2-proxy/templates/oauth2-proxy.cfg.template|oauth2_proxy|templates/oauth2-proxy.cfg.j2"
    "oauth2-proxy/nginx/apps.conf.template|oauth2_proxy|templates/apps.conf.j2"
    "oauth2-proxy/nginx/linshare.conf.template|oauth2_proxy|templates/linshare.conf.j2"
    "portal/www/config.json.template|portal_api|templates/config.json.j2"
    "sync-in/config/environment.yaml.template|syncin|templates/environment.yaml.j2"
)

# Templates sans j2 Ansible correspondant (attendu — deploy.sh only)
declare -a TEMPLATES_DEPLOY_ONLY=(
    "headscale/acls.yaml.template"
    "headscale/Caddyfile.template"
    "oauth2-proxy/nginx/sync-in.conf.template"
    "oauth2-proxy/templates/.env.template"
    "portal/.env.template"
    "portal/nginx/portal.conf.template"
)

# Variables à ignorer dans les .template (nginx vars, commentaires)
declare -a IGNORED_VARS=("VAR")

# ---------------------------------------------------------------------------
# Fonctions d'extraction
# ---------------------------------------------------------------------------

# Extrait les variables ${VAR} d'un fichier .template
# - Ignore les lignes de commentaire (#)
# - Ignore les variables dans la liste IGNORED_VARS
# Retourne une liste normalisée en minuscules, une par ligne (vide si aucune)
extract_template_vars() {
    local file="$1"
    local ignored_pattern
    ignored_pattern=$(printf '%s\n' "${IGNORED_VARS[@]}" | paste -sd '|')

    grep -v '^\s*#' "${file}" \
        | grep -oP '\$\{([A-Z][A-Z0-9_]{2,})\}' \
        | grep -oP '[A-Z][A-Z0-9_]+' \
        | grep -vP "^(${ignored_pattern})$" \
        | tr '[:upper:]' '[:lower:]' \
        | sort -u \
        || true
}

# Extrait les variables d'un fichier .j2
# - Capture {{ var }}, {{ var | filter }}, et var dans les expressions Jinja2
# - Normalise en supprimant le préfixe vault_
# - Exclut les mots-clés Jinja2
extract_j2_vars() {
    local file="$1"
    local jinja_keywords='^(if|else|elif|endif|for|in|not|and|or|true|false|none|loop|item|hostvars|groups|inventory_hostname|ansible|block|rescue|always|set_fact|include|import|range|dict|list|namespace|defined|undefined|string|number|callable|iterable|mapping|sequence|sameas)$'

    {
        # {{ var }}, {{ var | filter }}, {{ var if ... }}
        grep -oP '\{\{[\s-]*\K[a-z][a-z0-9_]+(?=[\s|}\-])' "${file}" || true

        # Variables dans les expressions : + var_name, , var_name, (var_name
        grep -oP '(?<=[+\s,(])\s*\K[a-z][a-z0-9_]+(?=\s*[+,)\s])' "${file}" || true
    } \
        | grep -vP "${jinja_keywords}" \
        | sed 's/^vault_//' \
        | sort -u \
        || true
}

# ---------------------------------------------------------------------------
# Comparaison d'une paire
# ---------------------------------------------------------------------------
check_pair() {
    local template_rel="$1"
    local role="$2"
    local j2_rel="$3"

    local template_file="${PROD_DIR}/${template_rel}"
    local j2_file="${ROLES_DIR}/${role}/${j2_rel}"
    local pair_ok=1

    # Filtrer par module si demandé
    if [[ -n "${FILTER_MODULE}" && "${role}" != "${FILTER_MODULE}" ]]; then
        return 0
    fi

    header "$(basename "${template_rel}") → ${role}/$(basename "${j2_rel}")"
    info "  template : ${template_rel}"
    info "  j2       : roles/${role}/${j2_rel}"

    # Vérifier l'existence des fichiers
    if [[ ! -f "${template_file}" ]]; then
        warn "Template introuvable (supprimé ?): ${template_rel}"
        (( WARNINGS++ )) || true
        return 0
    fi

    if [[ ! -f "${j2_file}" ]]; then
        err "J2 manquant dans ansible-toolbox: roles/${role}/${j2_rel}"
        if [[ "${FIX_HINT}" == "1" ]]; then
            echo -e "     ${CYAN}→ Créer: ${ROLES_DIR}/${role}/${j2_rel}${NC}"
        fi
        (( ERRORS++ )) || true
        return 0
    fi

    # Extraire les variables
    local template_vars j2_vars
    template_vars=$(extract_template_vars "${template_file}") || true
    j2_vars=$(extract_j2_vars "${j2_file}") || true

    # Variables du template absentes du j2
    local missing_in_j2
    missing_in_j2=$(comm -23 \
        <(echo "${template_vars}" | sort) \
        <(echo "${j2_vars}" | sort) \
    ) || true

    # Variables du j2 absentes du template (informatif seulement)
    local extra_in_j2
    extra_in_j2=$(comm -13 \
        <(echo "${template_vars}" | sort) \
        <(echo "${j2_vars}" | sort) \
    ) || true

    if [[ -z "${missing_in_j2}" ]]; then
        ok "Synchronisé ($(echo "${template_vars}" | grep -c . || echo 0) variables)"
    else
        err "Variables du .template absentes du .j2 :"
        while IFS= read -r var; do
            [[ -z "${var}" ]] && continue
            echo -e "     ${RED}  - \${${var^^}}${NC} → absente (attendu: ${var} ou vault_${var})"
        done <<< "${missing_in_j2}"
        pair_ok=0
        (( ERRORS++ )) || true
    fi

    if [[ -n "${extra_in_j2}" ]] && [[ "${QUIET}" != "1" ]]; then
        local count
        count=$(echo "${extra_in_j2}" | grep -c . || echo 0)
        info "  +${count} variables Ansible supplémentaires dans .j2 (normal)"
    fi

    return 0
}

# ---------------------------------------------------------------------------
# Vérification des templates sans j2 (deploy.sh only)
# ---------------------------------------------------------------------------
check_deploy_only() {
    if [[ -n "${FILTER_MODULE}" ]]; then return 0; fi

    header "Templates deploy.sh uniquement (pas de j2 Ansible attendu)"
    for tpl_rel in "${TEMPLATES_DEPLOY_ONLY[@]}"; do
        local tpl_file="${PROD_DIR}/${tpl_rel}"
        if [[ -f "${tpl_file}" ]]; then
            info "  deploy.sh only: ${tpl_rel}"
        else
            warn "  Template disparu: ${tpl_rel}"
            (( WARNINGS++ )) || true
        fi
    done
}

# ---------------------------------------------------------------------------
# Détection de templates non référencés dans le mapping
# ---------------------------------------------------------------------------
check_unmapped_templates() {
    if [[ -n "${FILTER_MODULE}" ]]; then return 0; fi

    header "Vérification des templates non référencés"

    # Construire la liste des templates connus
    local known_templates=()
    for pair in "${TEMPLATE_PAIRS[@]}"; do
        known_templates+=("$(cut -d'|' -f1 <<< "${pair}")")
    done
    for tpl in "${TEMPLATES_DEPLOY_ONLY[@]}"; do
        known_templates+=("${tpl}")
    done

    # Trouver tous les .template dans prod/
    local found_unmapped=0
    while IFS= read -r tpl_file; do
        local tpl_rel="${tpl_file#${PROD_DIR}/}"
        local is_known=0
        for known in "${known_templates[@]}"; do
            if [[ "${tpl_rel}" == "${known}" ]]; then
                is_known=1
                break
            fi
        done
        if [[ "${is_known}" == "0" ]]; then
            warn "Template non référencé dans le mapping: ${tpl_rel}"
            (( WARNINGS++ )) || true
            found_unmapped=1
        fi
    done < <(find "${PROD_DIR}" -name "*.template" | sort)

    if [[ "${found_unmapped}" == "0" ]]; then
        ok "Tous les templates sont référencés dans le mapping"
    fi
}

# ---------------------------------------------------------------------------
# Vérification de la whitelist envsubst dans deploy.sh
# Détecte les variables utilisées dans les .template mais absentes de la
# whitelist envsubst → seraient substituées par une chaîne vide silencieusement
# ---------------------------------------------------------------------------

# Construit la liste des variables autorisées par envsubst :
# - Variables de .env.example (seraient dans .env à l'exécution)
# - Variables calculées extraites de build_envsubst_vars dans deploy.sh
build_envsubst_whitelist() {
    local env_example="${PROD_DIR}/.env.example"
    local deploy_sh="${PROD_DIR}/deploy.sh"

    # Variables du .env.example
    local env_vars=""
    if [[ -f "${env_example}" ]]; then
        env_vars=$(grep -v '^\s*#' "${env_example}" \
            | grep -v '^\s*$' \
            | cut -d= -f1 \
            | tr '[:upper:]' '[:lower:]' \
            | sort -u)
    fi

    # Variables calculées dans build_envsubst_vars (lignes _ENVSUBST_VARS=... \$VAR)
    # Le lookahead (?<=\\\$) extrait le nom sans le préfixe \$
    # [A-Z0-9_]+ inclut les chiffres (GUAC16, OAUTH2...)
    local calc_vars=""
    if [[ -f "${deploy_sh}" ]]; then
        calc_vars=$(grep '_ENVSUBST_VARS.*\\\$' "${deploy_sh}" \
            | grep -oP '(?<=\\\$)[A-Z0-9_]+' \
            | tr '[:upper:]' '[:lower:]' \
            | sort -u) || true
    fi

    { echo "${env_vars}"; echo "${calc_vars}"; } | grep -v '^\s*$' | sort -u
}

check_envsubst_whitelist() {
    if [[ "${SKIP_ENVSUBST}" == "1" ]]; then return 0; fi

    header "Vérification whitelist envsubst (deploy.sh)"

    local deploy_sh="${PROD_DIR}/deploy.sh"
    if [[ ! -f "${deploy_sh}" ]]; then
        warn "deploy.sh introuvable: ${deploy_sh}"
        (( WARNINGS++ )) || true
        return 0
    fi

    # Vérifier absence de conflits de merge dans deploy.sh
    if grep -q '<<<<<<\|>>>>>>>' "${deploy_sh}"; then
        err "Conflits de merge non résolus dans deploy.sh !"
        (( ERRORS++ )) || true
        return 0
    fi

    local whitelist
    whitelist=$(build_envsubst_whitelist)
    local whitelist_count
    whitelist_count=$(echo "${whitelist}" | grep -c . || echo 0)
    info "  Whitelist: ${whitelist_count} variables autorisées (.env.example + calculées)"

    local found_issues=0
    while IFS= read -r tpl_file; do
        local tpl_rel="${tpl_file#${PROD_DIR}/}"

        # Filtrer par module si demandé
        if [[ -n "${FILTER_MODULE}" ]]; then
            local module_dir
            module_dir=$(echo "${tpl_rel}" | cut -d/ -f1 | tr '-' '_')
            [[ "${module_dir}" != "${FILTER_MODULE}" ]] && continue
        fi

        # Variables utilisées dans ce template (hors commentaires)
        local tpl_vars
        tpl_vars=$(extract_template_vars "${tpl_file}") || true
        [[ -z "${tpl_vars}" ]] && continue

        # Variables absentes de la whitelist
        local missing
        missing=$(comm -23 \
            <(echo "${tpl_vars}" | sort) \
            <(echo "${whitelist}" | sort) \
        ) || true

        if [[ -n "${missing}" ]]; then
            err "$(basename "${tpl_file}") — variables hors whitelist envsubst (→ vide silencieux) :"
            while IFS= read -r var; do
                [[ -z "${var}" ]] && continue
                echo -e "     ${RED}  - \${${var^^}}${NC}"
                if [[ "${FIX_HINT}" == "1" ]]; then
                    echo -e "     ${CYAN}  → Ajouter dans .env.example OU dans build_envsubst_vars() de deploy.sh${NC}"
                fi
            done <<< "${missing}"
            found_issues=1
            (( ERRORS++ )) || true
        fi
    done < <(find "${PROD_DIR}" -name "*.template" | sort)

    if [[ "${found_issues}" == "0" ]]; then
        ok "Toutes les variables des templates sont dans la whitelist envsubst"
    fi
}

# ---------------------------------------------------------------------------
# Résumé final
# ---------------------------------------------------------------------------
print_summary() {
    echo ""
    echo -e "${BOLD}═══════════════════════════════════════${NC}"
    echo -e "${BOLD} Résumé de synchronisation${NC}"
    echo -e "${BOLD}═══════════════════════════════════════${NC}"

    if [[ "${ERRORS}" -eq 0 && "${WARNINGS}" -eq 0 ]]; then
        echo -e "${GREEN}${BOLD} ✓ Tout est synchronisé${NC}"
    else
        [[ "${ERRORS}" -gt 0 ]]   && echo -e "${RED}   ${ERRORS} erreur(s) critique(s)${NC}"
        [[ "${WARNINGS}" -gt 0 ]] && echo -e "${YELLOW}   ${WARNINGS} avertissement(s)${NC}"
    fi
    echo ""

    if [[ "${FIX_HINT}" != "1" ]] && [[ "${ERRORS}" -gt 0 ]]; then
        echo -e "  ${CYAN}Relancez avec --fix-hint pour voir les suggestions de correction${NC}"
    fi
}

# ---------------------------------------------------------------------------
# Point d'entrée
# ---------------------------------------------------------------------------
echo -e "${BOLD}Vérification de synchronisation templates${NC}"
echo -e "  Dépôt   : ${REPO_DIR}"
[[ "${SKIP_ANSIBLE}" != "1" ]]   && echo -e "  Ansible : ${ANSIBLE_DIR}"
[[ -n "${FILTER_MODULE}" ]]      && echo -e "  Module  : ${FILTER_MODULE}"
[[ "${SKIP_ANSIBLE}" == "1" ]]   && echo -e "  Mode    : whitelist envsubst uniquement"
[[ "${SKIP_ENVSUBST}" == "1" ]]  && echo -e "  Mode    : synchronisation Ansible uniquement"

# --- Vérification 1 : whitelist envsubst deploy.sh ---
check_envsubst_whitelist

# --- Vérification 2 : synchronisation templates ↔ j2 Ansible ---
if [[ "${SKIP_ANSIBLE}" != "1" ]]; then
    if [[ ! -d "${ROLES_DIR}" ]]; then
        warn "ansible-toolbox introuvable (${ROLES_DIR}) — vérification Ansible ignorée"
        warn "Utilisez --ansible-dir ou --skip-ansible"
        (( WARNINGS++ )) || true
    else
        for pair in "${TEMPLATE_PAIRS[@]}"; do
            IFS='|' read -r tpl_rel role j2_rel <<< "${pair}"
            check_pair "${tpl_rel}" "${role}" "${j2_rel}"
        done
        check_deploy_only
        check_unmapped_templates
    fi
fi

print_summary

exit "${ERRORS}"
