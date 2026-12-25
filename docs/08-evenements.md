# Événements Redis (palier 15)

Le sujet demande un troisième service qui communique avec un autre par une liste d'événements, avec Redis. Ici, le `tournament-service` (émetteur) prévient l'`entraineur` (récepteur) qu'un tournoi vient d'être importé, et l'entraîneur recalcule le modèle de matchs et les archétypes ([07-apprentissage.md](07-apprentissage.md)). Le code tient dans deux fichiers : `services/tournament-service/app/events.py` et `app/entraineur.py`.

## Le service et l'événement

- **Entraîneur** : même image que le `tournament-service`, autre commande (`python -m app.entraineur`). Deployment `entraineur` à une réplique sur Kubernetes (`k8s/entraineur/`), service `entraineur` dans Compose. Il remplace l'ancien CronJob `entrainement` de 7 h : le modèle est à jour juste après l'import au lieu d'une heure fixe.
- **Événement `TournoiImporte`**, publié après le commit de chaque nouveau tournoi scrapé (route REST `/internal/import` ou appel gRPC `Import`). Un tournoi déjà en base n'en produit pas, une saisie locale non plus (le modèle n'utilise que les tournois scrapés). C'est un fait passé, pas un ordre : l'émetteur ne sait pas qui le lit.

```json
{
  "id": "8bdb85cb-0fb0-4cd8-bc17-0bb0afc5debf",
  "type": "TournoiImporte",
  "version": 1,
  "date": "2026-12-25T03:19:45+00:00",
  "tournoi": {"id": 3, "format": "M-C", "source_url": "https://play.limitlesstcg.com/tournament/..."}
}
```

## Les listes Redis

| Liste | Écrite par | Rôle |
|---|---|---|
| `evenements` | `tournament-service` (`LPUSH`) | événements en attente |
| `evenements:en-cours` | entraîneur (`BLMOVE evenements evenements:en-cours RIGHT LEFT`) | lot en cours de traitement, vidé (`DEL`) après l'entraînement |

`BLMOVE` déplace l'événement de façon atomique : s'il est pris, il est dans `evenements:en-cours`, jamais perdu entre les deux listes. Les événements sortent dans l'ordre d'arrivée (`LPUSH` à gauche, prise à droite).

## Un entraînement par lot

Un passage du scraper importe 20 à 30 tournois, donc autant d'événements. L'entraîneur prend le premier, puis tous ceux qui arrivent à moins de 30 secondes d'écart (`CALME`, variable d'environnement), et n'entraîne qu'une fois. Un événement arrivé pendant l'entraînement reste dans `evenements` et lance le lot suivant.

L'entraînement recalcule tout depuis la base : un événement traité deux fois ne change pas le résultat. Le contenu de l'événement n'est donc qu'affiché dans les logs, et un événement écrit à la main (même mal formé) relance simplement l'entraînement.

## Pannes

| Cas | Effet |
|---|---|
| Redis arrêté pendant un import | L'import réussit (201), avec une seule tentative de connexion (pas de nouvelles tentatives de redis-py) : le tournoi est en base, l'erreur est écrite dans les logs du `tournament-service`. Le modèle sera recalculé au prochain événement. |
| Redis arrêté pendant que l'entraîneur attend | L'entraîneur réessaie toutes les 5 secondes ; les événements déjà dans Redis sont gardés (`appendonly`). |
| Entraîneur arrêté (ou MySQL indisponible) pendant un entraînement | Le lot reste dans `evenements:en-cours` ; au redémarrage (Kubernetes ou `restart: unless-stopped`), l'entraîneur le reprend. Après 3 reprises du même lot (compteur `evenements:essais`), il l'abandonne : un lot qui fait toujours planter l'entraînement (mémoire dépassée, par exemple) ne bloque pas l'entraîneur sans fin. |
| Un format échoue à l'entraînement | Son ancien modèle reste en base ; le lot est vidé, le prochain import relance. |

Limites : une seule réplique Redis (stratégie `Recreate`), avec un volume `emptyDir` sur Kubernetes (les événements en attente survivent à un redémarrage du conteneur, pas à la suppression du pod). Une liste ne sert qu'un consommateur : si un autre service voulait le même événement, il faudrait un Stream Redis avec groupes de consommateurs (ou RabbitMQ). Pas de mot de passe Redis : la NetworkPolicy `redis` n'ouvre le port 6379 qu'au `tournament-service` et à l'entraîneur (vérifié par le smoke test).

## Tester avec redis-cli

```bash
# Docker Compose
docker compose exec redis redis-cli LRANGE evenements 0 -1      # événements en attente
docker compose exec redis redis-cli LPUSH evenements manuel     # relance l'entraînement à la main
docker compose logs -f entraineur                               # « 1 événement(s), entraînement ; dernier : manuel »

# Kubernetes
kubectl -n pokemon exec deploy/redis -- redis-cli LPUSH evenements manuel
kubectl -n pokemon logs -f deploy/entraineur
```

Les tests automatiques sont dans `services/tournament-service/tests/test_events.py` (un événement par nouveau tournoi, aucun pour un tournoi déjà importé, import réussi sans Redis, un seul entraînement pour cinq imports, reprise d'un lot interrompu, abandon après 3 reprises, événement écrit à la main). Le smoke test écrit un événement avec `redis-cli` et attend qu'il apparaisse dans les logs de l'entraîneur.
