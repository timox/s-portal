#!/usr/bin/env bash
# =============================================================================
# Compare les rendus d'une référence git et de l'arbre de travail
# =============================================================================
# Garde-fou de refonte (gabarit HAProxy, noms de groupes, inventaire) : chaque
# version est rendue avec SON propre dépôt (gabarits, defaults, inventaire) par
# tests/render-snapshot.yml, sans contacter de VM. Fichiers comparés :
# haproxy.cfg, oauth2-proxy.cfg, config.json du portail, policy-manifest.json,
# settings.json d'Etherpad, groupes Keycloak et variables d'accès résolues.
#
# Normalisation avant comparaison (ce qui ne change rien pour les services) :
#   - haproxy.cfg : sections « backend » triées par nom (leur ordre est sans
#     effet) ; frontends et règles comparés dans l'ordre ;
#   - JSON valide : clés triées, mise en forme canonique ;
#   - autres fichiers : commentaires « # » retirés, espaces réduits.
# Toute différence restante fait échouer le script.
#
# Usage, depuis n'importe où dans le dépôt :
#   ansible/tests/compare-render.sh             # HEAD contre l'arbre de travail
#   ansible/tests/compare-render.sh origin/main
#
# Code retour : 0 rendus équivalents, 1 différence, 2 erreur de rendu.
# =============================================================================
set -euo pipefail

ref="${1:-HEAD}"
repo="$(git -C "$(dirname "$0")" rev-parse --show-toplevel)"
work="$(mktemp -d)"
trap 'git -C "$repo" worktree remove --force "$work/ref" >/dev/null 2>&1 || true; rm -rf "$work"' EXIT

render() {  # $1 = racine d'un dépôt, $2 = répertoire de sortie
  # Le playbook d'instantané de l'arbre de travail sert aux deux versions :
  # une référence antérieure à son introduction peut ainsi être rendue aussi.
  if [ "$1" != "$repo" ]; then
    mkdir -p "$1/ansible/tests"
    cp "$repo/ansible/tests/render-snapshot.yml" "$1/ansible/tests/"
  fi
  if ! (cd "$1/ansible" && ansible-playbook tests/render-snapshot.yml \
          -e "snapshot_dir=$2" >"$2.log" 2>&1); then
    echo "Échec du rendu dans $1 :" >&2
    grep -E 'fatal|failed:|ERROR' "$2.log" | cut -c1-400 >&2 || tail -20 "$2.log" >&2
    exit 2
  fi
}

normalize() {  # $1 = fichier
  case "$1" in
    *haproxy.cfg)
      # L'ordre des sections « backend » n'a aucun effet dans HAProxy : elles sont
      # comparées triées par nom. Tout le reste (global, defaults, frontends, et
      # donc l'ordre des règles) est comparé dans l'ordre du fichier.
      sed -E -e '/^[[:space:]]*#/d' -e 's/[[:space:]]+/ /g' -e 's/^ //' -e 's/ $//' -e '/^$/d' "$1" \
        | python3 -c '
import sys
head, backends, cur = [], {}, None
for line in sys.stdin:
    if line.startswith("backend "):
        cur = line.split()[1]; backends[cur] = [line]
    elif cur and not line.split(" ")[0] in ("frontend", "listen", "global", "defaults", "userlist", "resolvers", "peers", "cache", "http-errors", "ring", "program"):
        backends[cur].append(line)
    else:
        cur = None; head.append(line)
sys.stdout.write("".join(head) + "".join("".join(backends[k]) for k in sorted(backends)))'
      return ;;
  esac
  if python3 -c 'import json,sys; json.load(open(sys.argv[1]))' "$1" 2>/dev/null; then
    python3 -c 'import json,sys; print(json.dumps(json.load(open(sys.argv[1])), indent=1, sort_keys=True, ensure_ascii=False))' "$1"
  else
    sed -E -e '/^[[:space:]]*#/d' -e 's/[[:space:]]+/ /g' -e 's/^ //' -e 's/ $//' -e '/^$/d' "$1"
  fi
}

git -C "$repo" worktree add --detach "$work/ref" "$ref" >/dev/null 2>&1
render "$work/ref" "$work/ref.out"
render "$repo" "$work/new.out"

status=0
for f in $(cd "$work/ref.out" && ls; cd "$work/new.out" && ls); do echo "$f"; done | sort -u >"$work/files"
while read -r f; do
  a="$work/ref.out/$f"; b="$work/new.out/$f"
  if [ ! -f "$a" ] || [ ! -f "$b" ]; then
    echo "DIFFÉRENCE $f : présent d'un seul côté" >&2; status=1; continue
  fi
  if diff -u --label "$ref/$f" --label "arbre/$f" <(normalize "$a") <(normalize "$b"); then
    printf 'OK  %-24s (texte brut : %s lignes modifiées)\n' "$f" "$(diff "$a" "$b" | grep -c '^[<>]' || true)"
  else
    echo "DIFFÉRENCE $f (ci-dessus)" >&2; status=1
  fi
done <"$work/files"

[ "$status" -eq 0 ] && echo "Rendus équivalents." || echo "Les rendus diffèrent." >&2
exit "$status"
