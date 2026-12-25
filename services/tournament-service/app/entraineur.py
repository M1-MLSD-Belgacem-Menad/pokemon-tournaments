"""Entraîneur : python -m app.entraineur (Deployment `entraineur`, service `entraineur` de Compose).

Attend les événements TournoiImporte de la liste Redis (app/events.py) et réentraîne le modèle de matchup
et les archétypes (app/train.py). Un passage du scraper importe 20 à 30 tournois, donc autant d'événements :
l'entraîneur prend tous ceux qui arrivent à moins de CALME secondes d'écart et n'entraîne qu'une fois.
L'entraînement recalcule tout depuis la base : un événement reçu deux fois ne change rien (idempotent).
"""

import os
import sys
import time

import redis

from app import events, train

# Secondes sans nouvel événement avant d'entraîner.
CALME = int(os.environ.get("CALME", "30"))
# Reprises d'un même lot après un arrêt pendant l'entraînement (mémoire dépassée, MySQL absent...) :
# au-delà, le lot est abandonné, sinon l'entraîneur redémarrerait et replanterait sans fin.
MAX_REPRISES = 3


def wait_batch(r: redis.Redis, calme: int = CALME) -> list[str]:
    """Événements d'un lot, déplacés un par un de `evenements` vers `evenements:en-cours`.

    Le lot part de ceux restés en cours (arrêt pendant un entraînement) et se termine après CALME secondes
    sans nouvel événement. Sans aucun événement, l'attente continue.
    """
    batch = r.lrange(events.PROCESSING, 0, -1)
    if batch and r.incr(events.ATTEMPTS) > MAX_REPRISES:
        print(
            f"lot de {len(batch)} événement(s) abandonné après {MAX_REPRISES} reprises",
            file=sys.stderr,
        )
        r.delete(events.PROCESSING, events.ATTEMPTS)
        batch = []
    while True:
        if event := r.blmove(events.READY, events.PROCESSING, calme, "RIGHT", "LEFT"):
            batch.append(event)
        elif batch:
            return batch


def handle(r: redis.Redis, calme: int = CALME) -> int:
    """Un lot : attente, un seul entraînement, puis vidage de `evenements:en-cours`. Renvoie la taille du lot.

    Le contenu des événements n'est qu'affiché : l'entraînement relit tout en base. Un événement mal formé
    (écrit à la main avec redis-cli) déclenche donc aussi un entraînement, sans bloquer la liste.
    """
    batch = wait_batch(r, calme)
    print(
        f"{len(batch)} événement(s), entraînement ; dernier : {batch[-1][:300]}",
        flush=True,
    )
    if train.run():
        print("un format a échoué, son ancien modèle reste en base", file=sys.stderr)
    # Même en échec : réessayer sur les mêmes données échouerait pareil ; le prochain import relance.
    # Erreur MySQL pendant train.run() : le processus s'arrête, Kubernetes le relance et le lot,
    # resté dans `evenements:en-cours`, est repris.
    r.delete(events.PROCESSING, events.ATTEMPTS)
    print("entraînement terminé", flush=True)  # attendu par demo.sh
    return len(batch)


def main() -> None:
    # socket_timeout supérieur à l'attente de BLMOVE, sinon le client couperait l'attente lui-même.
    r = events.client(timeout=CALME + 10)
    while True:
        try:
            handle(r)
        # Redis redémarre : on réessaie, rien n'est perdu de la liste.
        except redis.RedisError as e:
            print(
                f"Redis injoignable ({e}), nouvel essai dans 5 s",
                file=sys.stderr,
                flush=True,
            )
            time.sleep(5)


if __name__ == "__main__":
    main()
