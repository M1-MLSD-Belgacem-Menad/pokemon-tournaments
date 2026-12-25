"""Événements Redis entre le tournament-service (émetteur) et l'entraîneur (récepteur), docs/08-evenements.md.

Liste Redis `evenements` : le tournament-service y ajoute un événement TournoiImporte (LPUSH) après chaque
nouveau tournoi scrapé ; l'entraîneur le déplace dans `evenements:en-cours` (BLMOVE), réentraîne le modèle,
puis vide `evenements:en-cours`. Un événement pris mais pas encore traité (entraîneur arrêté en plein
entraînement) reste dans `evenements:en-cours` et sera traité au redémarrage.
"""

import datetime
import json
import os
import sys
import uuid

import redis
from redis.backoff import NoBackoff
from redis.retry import Retry

READY = "evenements"
PROCESSING = "evenements:en-cours"
ATTEMPTS = (
    "evenements:essais"  # reprises du lot en cours après un arrêt de l'entraîneur
)


def client(timeout: float | None = None, retry: bool = True) -> redis.Redis:
    """retry=False : une seule tentative (pas les 3 nouvelles tentatives par défaut de redis-py)."""
    return redis.Redis(
        retry=None if retry else Retry(NoBackoff(), 0),
        host=os.environ.get("REDIS_HOST", "redis"),
        port=int(os.environ.get("REDIS_PORT", "6379")),
        socket_connect_timeout=2,
        socket_timeout=timeout,
        decode_responses=True,
    )


def tournament_imported(tournament_id: int, fmt: str, source_url: str) -> dict:
    """Événement TournoiImporte : un fait passé (pas un ordre), avec son identité, son type, sa version et sa date."""
    return {
        "id": str(uuid.uuid4()),
        "type": "TournoiImporte",
        "version": 1,
        "date": datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds"),
        "tournoi": {"id": tournament_id, "format": fmt, "source_url": source_url},
    }


def publish(event: dict) -> bool:
    """Ajoute l'événement à la liste. Redis injoignable : message d'erreur, mais l'import reste réussi
    (le tournoi est déjà en base ; le modèle sera réentraîné au prochain événement)."""
    try:
        # Une seule tentative : Redis absent ne doit pas ralentir chaque import de plusieurs secondes.
        client(timeout=2, retry=False).lpush(READY, json.dumps(event))
        return True
    except redis.RedisError as e:
        print(
            f"événement {event['type']} non publié, Redis injoignable : {e}",
            file=sys.stderr,
        )
        return False
