#!/usr/bin/env bash
# Vérifie un déploiement de k8s/ sur le cluster visé par kubectl (minikube, kind en CI, GKE) :
# pods prêts, gateway en HTTPS, /internal/ fermé, limite de débit de la connexion, NetworkPolicy,
# droits des comptes de service, Pod Security, HorizontalPodAutoscaler (existence), événements Redis.
# Prérequis : kubectl apply -k k8s/ fait, ingress-nginx installé. Pas besoin de /etc/hosts ni de tunnel.
# Usage : k8s/smoke-test.sh
set -euo pipefail

NS=pokemon
HOST=pokemon.local
HTTPS_PORT=18443
HTTP_PORT=18080
failures=0

check() { # check <description> <attendu> <obtenu>
  if [ "$2" = "$3" ]; then
    echo "ok    $1"
  else
    echo "ECHEC $1 : attendu « $2 », obtenu « $3 »"
    failures=$((failures + 1))
  fi
}

# Code HTTP renvoyé par la gateway, en résolvant pokemon.local vers le port-forward.
status() { # status <méthode> <url> [arguments curl]
  curl -sk --max-time 10 -o /dev/null -w '%{http_code}' -X "$1" "$2" "${@:3}" \
    --resolve "$HOST:$HTTPS_PORT:127.0.0.1" --resolve "$HOST:$HTTP_PORT:127.0.0.1" || true
}

# Ouverture d'une connexion TCP depuis un pod : « ouvert », « bloqué » (TimeoutError) ou l'erreur.
connect() { # connect <déploiement> <hôte> <port>
  local out
  if out=$(kubectl -n "$NS" exec "deploy/$1" -c "$1" -- .venv/bin/python -c \
    "import socket; socket.create_connection(('$2', $3), timeout=3)" 2>&1); then
    echo ouvert
  elif grep -q TimeoutError <<<"$out"; then
    echo bloqué
  else
    tail -1 <<<"$out"
  fi
}

# rollout status attend aussi l'arrêt des anciens pods (« available » est déjà vrai pendant une mise à jour).
echo "Attente des déploiements..."
for deployment in $(kubectl -n "$NS" get deployment -o name); do
  kubectl -n "$NS" rollout status "$deployment" --timeout=300s >/dev/null
done

# Sortie du port-forward gardée : affichée en cas d'échec (port déjà pris, connexion perdue...).
port_forward_log=$(mktemp)
kubectl -n ingress-nginx port-forward svc/ingress-nginx-controller \
  "$HTTPS_PORT:443" "$HTTP_PORT:80" >"$port_forward_log" 2>&1 &
port_forward=$!
# Le port-forward peut déjà être mort : son arrêt ne doit pas changer le code de sortie.
trap 'rm -f "$port_forward_log"; kill "$port_forward" 2>/dev/null || true' EXIT
# Juste après un déploiement, nginx répond 404 le temps de charger la règle de l'Ingress, puis 503
# tant qu'il n'a pas les adresses des pods prêts : on attend que les trois services répondent (1 min max).
# /api/auth/me sans jeton (401) sonde le user-service sans toucher à la limite de débit de la connexion :
# la rafale plus bas est la seule série de requêtes de connexion.
for _ in $(seq 30); do
  codes="$(status GET "https://$HOST:$HTTPS_PORT/health") $(status GET "https://$HOST:$HTTPS_PORT/api/formats")"
  codes="$codes $(status GET "https://$HOST:$HTTPS_PORT/api/auth/me")"
  case "$codes" in *000* | *404* | *503*) sleep 2 ;; *) break ;; esac
done

echo "Autoscaling"
# Existence et cible seulement : les métriques demandent metrics-server (absent du kind de la CI) et du temps.
for d in frontend tournament-service user-service; do
  check "HPA $d : cible CPU définie" 70 \
    "$(kubectl -n "$NS" get hpa "$d" -o jsonpath='{.spec.metrics[0].resource.target.averageUtilization}' 2>/dev/null || true)"
done

echo "Gateway"
check "page d'accueil en HTTPS" 200 "$(status GET "https://$HOST:$HTTPS_PORT/")"
check "API des tournois" 200 "$(status GET "https://$HOST:$HTTPS_PORT/api/tournaments")"
check "API des comptes (sans jeton)" 401 "$(status GET "https://$HOST:$HTTPS_PORT/api/auth/me")"
check "HTTP redirigé vers HTTPS" 308 "$(status GET "http://$HOST:$HTTP_PORT/")"
check "/internal/import fermé depuis l'extérieur" 404 "$(status POST "https://$HOST:$HTTPS_PORT/internal/import")"
# Limite de débit de la connexion (Ingress gateway-auth : 20 requêtes/minute + rafale de 20, partagées entre
# /api/auth/login et le /login du frontend) : rafale en alternant les deux chemins, une réponse acceptée
# (un pod répond : un 503 seul pourrait venir d'un service sans pod prêt) puis au moins un 503 par chemin.
# La limite se relâche d'une requête toutes les 3 s : un relancement immédiat du script passe aussi.
accepted_api=0 refused_api=0 accepted_front=0 refused_front=0
for _ in $(seq 20); do
  code=$(status POST "https://$HOST:$HTTPS_PORT/api/auth/login" -H 'Content-Type: application/json' \
    -d '{"username": "personne", "password": "mauvais"}')
  if [ "$code" = 503 ]; then refused_api=$((refused_api + 1)); elif [ "$code" != 000 ]; then accepted_api=$((accepted_api + 1)); fi
  code=$(status POST "https://$HOST:$HTTPS_PORT/login" -d 'username=personne&password=mauvais')
  if [ "$code" = 503 ]; then refused_front=$((refused_front + 1)); elif [ "$code" != 000 ]; then accepted_front=$((accepted_front + 1)); fi
done
check "rafale sur /api/auth/login : des réponses acceptées" oui "$([ "$accepted_api" -gt 0 ] && echo oui || echo non)"
check "rafale sur /api/auth/login : au moins une refusée (503)" oui "$([ "$refused_api" -gt 0 ] && echo oui || echo non)"
check "rafale sur /login (frontend) : des réponses acceptées" oui "$([ "$accepted_front" -gt 0 ] && echo oui || echo non)"
check "rafale sur /login (frontend) : au moins une refusée (503)" oui "$([ "$refused_front" -gt 0 ] && echo oui || echo non)"

echo "NetworkPolicy"
check "frontend -> mysql:3306" bloqué "$(connect frontend mysql 3306)"
check "frontend -> tournament-service:50051 (gRPC)" bloqué "$(connect frontend tournament-service 50051)"
check "frontend -> tournament-service:8000" ouvert "$(connect frontend tournament-service 8000)"
check "tournament-service -> mysql:3306" ouvert "$(connect tournament-service mysql 3306)"
check "user-service -> mysql:3306" ouvert "$(connect user-service mysql 3306)"
check "frontend -> redis:6379" bloqué "$(connect frontend redis 6379)"
check "tournament-service -> redis:6379" ouvert "$(connect tournament-service redis 6379)"
check "entraineur -> redis:6379" ouvert "$(connect entraineur redis 6379)"
check "entraineur -> mysql:3306" ouvert "$(connect entraineur mysql 3306)"

echo "Droits et utilisateurs"
can_i() { # can_i <compte> <verbe> <ressource> : yes ou no
  kubectl auth can-i --as="system:serviceaccount:$NS:$1" "$2" "$3" -n "$NS" || true
}
for sa in frontend tournament-service user-service scraper redis; do
  check "compte $sa : lire les secrets" no "$(can_i "$sa" get secrets)"
done
# lecteur : lecture seule des pods et de leurs logs, rien d'autre (moindre privilège).
check "compte lecteur : lister les pods" yes "$(can_i lecteur list pods)"
check "compte lecteur : lire les logs" yes "$(can_i lecteur get pods/log)"
check "compte lecteur : supprimer des pods" no "$(can_i lecteur delete pods)"
check "compte lecteur : lire les secrets" no "$(can_i lecteur get secrets)"
for d in frontend tournament-service user-service entraineur; do
  check "$d tourne en nobody" 65534 "$(kubectl -n "$NS" exec "deploy/$d" -c "$d" -- id -u)"
done
check "mysql tourne sous l'utilisateur mysql" 999 "$(kubectl -n "$NS" exec deploy/mysql -c mysql -- id -u)"
check "redis tourne sous l'utilisateur redis" 999 "$(kubectl -n "$NS" exec deploy/redis -c redis -- id -u)"
# Pod Security « restricted » : un pod sans securityContext (root possible) est refusé par l'API.
psa=$(kubectl -n "$NS" run psa-test --image=busybox --restart=Never --dry-run=server -- true 2>&1 || true)
check "pod non conforme refusé par Pod Security" refusé \
  "$(grep -q 'violates PodSecurity' <<<"$psa" && echo refusé || echo accepté)"

echo "Événements Redis"
# Événement écrit à la main avec redis-cli : l'entraîneur doit le prendre et réentraîner
# (30 s sans autre événement, puis l'entraînement : 2 min au plus).
marque="smoke-test-$(date +%s)"
kubectl -n "$NS" exec deploy/redis -c redis -- redis-cli LPUSH evenements "$marque" >/dev/null
recu=non
for _ in $(seq 24); do
  if kubectl -n "$NS" logs deploy/entraineur | grep -q "dernier : $marque"; then recu=oui; break; fi
  sleep 5
done
check "événement redis-cli reçu par l'entraîneur" oui "$recu"

if [ "$failures" -gt 0 ]; then
  echo "$failures vérification(s) en échec"
  echo "--- sortie du port-forward vers ingress-nginx :"
  cat "$port_forward_log"
  exit 1
fi
echo "Toutes les vérifications passent"
