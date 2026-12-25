import os

import pytest
from fastapi.testclient import TestClient

# Base MySQL jetable : un conteneur en local (voir README), le service `mysql` en CI.
# Les tables sont vidées après chaque test : on n'hérite jamais des DB_* du shell.
for key, default in {
    "HOST": "127.0.0.1",
    "PORT": "3307",
    "USER": "root",
    "PASSWORD": "test",
    "NAME": "tournament_test",
}.items():
    os.environ[f"DB_{key}"] = os.environ.get(f"TEST_DB_{key}", default)
# Redis jetable pour les événements : redis-server en local, le service `redis` en CI.
os.environ["REDIS_HOST"] = os.environ.get("TEST_REDIS_HOST", "127.0.0.1")
os.environ["REDIS_PORT"] = os.environ.get("TEST_REDIS_PORT", "6379")
os.environ["JWT_SECRET"] = "cle-de-test-" + "x" * 32
INTERNAL_TOKEN = os.environ["INTERNAL_TOKEN"] = "jeton-interne-" + "y" * 32
os.environ["GRPC_PORT"] = (
    "0"  # port libre : pas de conflit avec un service lancé à côté
)

from app import events
from app.db import connect
from app.main import app

TABLES = [
    "archetype_weight",
    "archetype",
    "matchup_weight",
    "matchup_model",
    "saved_team_pokemon",
    "saved_team",
    "game_match",
    "team_pokemon_move",
    "team_pokemon",
    "pokemon_type",
    "pokemon_stats",
    "type",
    "move",
    "item",
    "ability",
    "standing",
    "tournament",
    "player",
    "pokemon",
    "format",
]


@pytest.fixture
def client():
    # Le jeton interne est envoyé par défaut : les routes /internal/* sont fermées sans lui.
    with TestClient(
        app, headers={"X-Internal-Token": INTERNAL_TOKEN}
    ) as c:  # le `with` lance les migrations
        yield c


@pytest.fixture
def db(client):
    """Connexion directe pour vérifier ce qui est en base ; vide les tables après chaque test."""
    conn = connect()
    yield conn
    with conn.cursor() as cur:
        cur.execute("SET FOREIGN_KEY_CHECKS = 0")
        for table in TABLES:
            cur.execute(f"TRUNCATE TABLE {table}")
        cur.execute("SET FOREIGN_KEY_CHECKS = 1")
    conn.close()
    events.client().delete(events.READY, events.PROCESSING, events.ATTEMPTS)
