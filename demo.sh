#!/usr/bin/env bash
# Lance l'application en une commande, avec les images Docker Hub de la version de k8s/kustomization.yaml.
# Usage : ./demo.sh compose    -> Docker Compose, puis http://localhost:8080
#         ./demo.sh minikube   -> cluster minikube « pokemon-demo », smoke test, puis https://pokemon.local
#         ./demo.sh plus [N]   -> importe les N derniers tournois (50 par défaut) dans ce qui tourne, puis attend l'entraînement
#         ./demo.sh stop       -> arrête et supprime ce que le script a lancé (le .env est gardé)
# Linux, macOS, ou Windows depuis Git Bash (bash demo.sh compose). Prérequis : Docker, openssl ;
# pour minikube : minikube, kubectl et curl.
set -euo pipefail
cd "$(dirname "$0")"

VERSION=$(sed -n 's/.*newTag: *"\{0,1\}\([^"]*\)"\{0,1\}/\1/p' k8s/kustomization.yaml | head -1 | tr -d '\r')   # \r : clone Windows en CRLF
[ -n "$VERSION" ] || { echo "newTag introuvable dans k8s/kustomization.yaml" >&2; exit 1; }
HUB=belgacemmenad
# Noms dédiés : une pile Compose lancée à la main et un cluster minikube existant ne sont pas touchés.
PROJET=pokemon-demo
PROFIL=pokemon-demo

besoin() { # besoin <commande>... : arrête avec un message clair si un outil manque
  for outil in "$@"; do
    command -v "$outil" >/dev/null || { echo "« $outil » est introuvable : l'installer d'abord (voir le README)." >&2; exit 1; }
  done
  docker info >/dev/null 2>&1 || { echo "Docker ne répond pas : lancer Docker Desktop (ou le service docker)." >&2; exit 1; }
}

# .env : mots de passe et clés aléatoires (lettres et chiffres), seulement s'il n'existe pas.
creer_env() {
  [ -f .env ] && return
  echo "Création de .env (valeurs aléatoires)"
  cat > .env <<EOF
MYSQL_ROOT_PASSWORD=$(openssl rand -hex 16)
TOURNAMENT_DB_USER=tournament
TOURNAMENT_DB_PASSWORD=$(openssl rand -hex 16)
USER_DB_USER=users
USER_DB_PASSWORD=$(openssl rand -hex 16)
JWT_SECRET=$(openssl rand -hex 32)
INTERNAL_TOKEN=$(openssl rand -hex 32)
EOF
}

# Commande Compose avec les images publiées plutôt que construites : plus rapide, et ce sont celles du cluster.
images=""   # global : le trap s'exécute après la fonction
dc() {
  if [ -z "$images" ]; then
    images=$(mktemp)
    trap 'rm -f "$images"' EXIT
    cat > "$images" <<EOF
services:
  tournament-service: { image: $HUB/pokemon-tournament:$VERSION, pull_policy: always }
  user-service: { image: $HUB/pokemon-user:$VERSION, pull_policy: always }
  frontend: { image: $HUB/pokemon-frontend:$VERSION, pull_policy: always }
  scraper: { image: $HUB/pokemon-scraper:$VERSION, pull_policy: always }
  entraineur: { image: $HUB/pokemon-tournament:$VERSION, pull_policy: always }
EOF
  fi
  docker compose -p "$PROJET" -f docker-compose.yml -f "$images" "$@"
}

# Le modèle est réentraîné par l'entraîneur, à partir des événements Redis publiés à chaque nouveau tournoi
# importé. On attend la ligne « entraînement terminé » de plus qu'avant l'import (10 min au plus).
# Un événement « demo » est ajouté à la main : entraînement garanti même si aucun tournoi n'était nouveau.
# attendre_entrainement <commande qui écrit dans Redis...> -- <commande qui affiche les logs de l'entraîneur...>
termines() { "$@" 2>/dev/null | grep -c "entraînement terminé" || true; }
attendre_entrainement() {
  local redis=() avant
  while [ "$1" != -- ]; do redis+=("$1"); shift; done
  shift
  avant=$(termines "$@")
  "${redis[@]}" LPUSH evenements demo >/dev/null
  echo "== Entraînement du modèle par l'entraîneur (événements Redis), environ 1 min"
  for _ in $(seq 120); do
    if [ "$(termines "$@")" -gt "$avant" ]; then "$@" 2>/dev/null | grep -v "^$" | tail -3; return; fi
    sleep 5
  done
  echo "Entraînement non terminé après 10 min : voir les logs de l'entraîneur" >&2
  exit 1
}
redis_compose() { dc exec -T redis redis-cli "$@"; }
logs_compose() { dc logs --no-log-prefix entraineur; }
redis_k8s() { kubectl -n pokemon exec deploy/redis -- redis-cli "$@"; }
logs_k8s() { kubectl -n pokemon logs deploy/entraineur; }

compose() {
  besoin docker openssl
  creer_env
  echo "== Démarrage (images $VERSION)"
  dc up -d --wait
  echo "== Import des tournois (scraper)"
  dc run --rm scraper
  attendre_entrainement redis_compose -- logs_compose
  echo
  echo "Prêt : http://localhost:8080   (plus de tournois : ./demo.sh plus ; arrêt : ./demo.sh stop)"
}

# Lance un Job à partir d'un CronJob (le scraper), attend sa fin (réussite ou échec) et affiche la fin de ses logs.
# job <cronjob> [VAR=valeur...] : variables d'environnement changées pour ce Job seulement.
job() {
  local cj=$1 j="job/$1-manuel"
  shift
  kubectl -n pokemon delete "$j" --ignore-not-found
  kubectl -n pokemon create job --from="cronjob/$cj" "$cj-manuel" --dry-run=client -o yaml \
    | if [ $# -gt 0 ]; then kubectl set env --local -f - -o yaml "$@"; else cat; fi | kubectl apply -f -
  until [ -n "$(kubectl -n pokemon get "$j" -o jsonpath='{.status.succeeded}{.status.failed}')" ]; do sleep 5; done
  kubectl -n pokemon logs "$j" | tail -3
  [ "$(kubectl -n pokemon get "$j" -o jsonpath='{.status.succeeded}')" = 1 ] || { echo "$cj a échoué" >&2; exit 1; }
}

minikube_() {
  besoin docker openssl minikube kubectl curl
  creer_env
  echo "== Cluster minikube « $PROFIL » (kubectl le vise ensuite)"
  minikube start -p "$PROFIL" --cni=calico --memory=4096
  minikube -p "$PROFIL" addons enable ingress
  minikube -p "$PROFIL" addons enable metrics-server   # lu par les HorizontalPodAutoscaler (k8s/hpa.yaml)
  kubectl -n ingress-nginx rollout status deployment/ingress-nginx-controller --timeout=300s
  echo "== Déploiement (images $VERSION)"
  kubectl apply -f k8s/namespace.yaml
  kubectl -n pokemon create secret generic app-secrets --from-env-file=.env --dry-run=client -o yaml | kubectl apply -f -
  # Certificat auto-signé pour pokemon.local, refait s'il manque ou expire dans moins d'un jour.
  if [ ! -f tls.key ] || ! openssl x509 -checkend 86400 -noout -in tls.crt >/dev/null 2>&1; then
    # Même image qu'au README (openssl de macOS trop ancien pour -addext). --user : fichiers à soi sous Linux.
    # Git Bash : pas de conversion des chemins /out et /CN, et pwd -W donne le chemin Windows du dossier.
    MSYS_NO_PATHCONV=1 docker run --rm --user "$(id -u):$(id -g)" -v "$(pwd -W 2>/dev/null || pwd):/out" -w /out \
      alpine/openssl:3.5.8 req -x509 -newkey rsa:2048 -nodes -days 365 -subj "/CN=pokemon.local" \
      -addext "subjectAltName=DNS:pokemon.local" -keyout tls.key -out tls.crt
  fi
  kubectl -n pokemon create secret tls pokemon-tls --cert=tls.crt --key=tls.key --dry-run=client -o yaml | kubectl apply -f -
  kubectl apply -k k8s/
  kubectl -n pokemon wait --for=condition=available deployment --all --timeout=600s
  echo "== Vérifications"
  bash k8s/smoke-test.sh
  echo "== Import des tournois (scraper)"
  job scraper
  attendre_entrainement redis_k8s -- logs_k8s
  echo
  echo "Prêt. Pour ouvrir https://pokemon.local (certificat auto-signé à accepter) :"
  if [ "$(uname -s)" = Linux ]; then
    echo "  ajouter « $(minikube -p "$PROFIL" ip) pokemon.local » à /etc/hosts"
  else
    echo "  1. ajouter « 127.0.0.1 pokemon.local » au fichier hosts"
    echo "     (macOS : /etc/hosts ; Windows : C:\\Windows\\System32\\drivers\\etc\\hosts, en administrateur)"
    echo "  2. lancer « minikube -p $PROFIL tunnel » dans un autre terminal et le laisser ouvert"
  fi
  echo "Plus de tournois : ./demo.sh plus ; arrêt : ./demo.sh stop"
}

# Importe davantage de tournois dans la pile lancée par ce script (Compose ou minikube), puis réentraîne :
# il en faut assez pour le modèle de matchs et les archétypes. Les tournois déjà en base sont ignorés.
plus() {
  local n=${1:-50}
  case "$n" in ''|*[!0-9]*) echo "Nombre de tournois attendu, par exemple : ./demo.sh plus 50" >&2; exit 1 ;; esac
  besoin docker
  if [ -n "$(docker compose -p "$PROJET" ps -q 2>/dev/null)" ]; then
    echo "== Import des $n derniers tournois (Compose)"
    SCRAPE_LIMIT=$n dc run --rm scraper
    attendre_entrainement redis_compose -- logs_compose
  elif command -v minikube >/dev/null && minikube -p "$PROFIL" status >/dev/null 2>&1; then
    kubectl config use-context "$PROFIL" >/dev/null
    echo "== Import des $n derniers tournois (minikube)"
    job scraper "SCRAPE_LIMIT=$n"
    attendre_entrainement redis_k8s -- logs_k8s
  else
    echo "Rien de lancé par ce script : d'abord ./demo.sh compose ou ./demo.sh minikube." >&2
    echo "(Compose lancé à la main : SCRAPE_LIMIT=$n docker compose run --rm scraper ; l'entraîneur réentraîne ensuite)" >&2
    exit 1
  fi
  echo "Fait : recharger la page."
}

stop() {
  docker compose -p "$PROJET" down -v 2>/dev/null || true
  if command -v minikube >/dev/null; then minikube delete -p "$PROFIL"; fi
}

case "${1:-}" in
  compose) compose ;;
  minikube) minikube_ ;;
  plus) plus "${2:-}" ;;
  stop) stop ;;
  *) sed -n '3,8p' "$0"; exit 1 ;;
esac
