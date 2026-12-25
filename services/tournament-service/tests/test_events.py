"""Événements Redis : émission à l'import, lots de l'entraîneur, import qui réussit sans Redis."""

import json

import pytest
from test_import import make_payload

from app import entraineur, events


@pytest.fixture
def r(db):
    return events.client(timeout=5)


def payload(n: int) -> dict:
    p = make_payload()
    p["source_url"] = f"https://play.limitlesstcg.com/tournament/t{n}"
    return p


def test_import_publie_un_evenement(client, r):
    tournament_id = client.post("/internal/import", json=payload(1)).json()["id"]
    (raw,) = r.lrange(events.READY, 0, -1)
    event = json.loads(raw)
    assert event["type"] == "TournoiImporte" and event["version"] == 1
    assert event["tournoi"] == {
        "id": tournament_id,
        "format": "M-C",
        "source_url": "https://play.limitlesstcg.com/tournament/t1",
    }


def test_tournoi_deja_importe_sans_evenement(client, r):
    client.post("/internal/import", json=payload(1))
    assert client.post("/internal/import", json=payload(1)).status_code == 200
    assert r.llen(events.READY) == 1


def test_import_reussi_sans_redis(client, db, monkeypatch):
    monkeypatch.setenv("REDIS_PORT", "1")  # rien n'écoute : connexion refusée
    assert client.post("/internal/import", json=payload(1)).status_code == 201
    with db.cursor() as cur:
        cur.execute("SELECT COUNT(*) AS n FROM tournament")
        assert cur.fetchone()["n"] == 1


def test_un_seul_entrainement_par_lot(client, r, monkeypatch):
    runs = []
    monkeypatch.setattr(entraineur.train, "run", lambda: runs.append(1) or False)
    for n in range(5):
        client.post("/internal/import", json=payload(n))
    assert entraineur.handle(r, calme=1) == 5
    assert runs == [1]
    assert r.llen(events.READY) == 0 and r.llen(events.PROCESSING) == 0


def test_lot_reste_en_cours_si_entrainement_plante(client, r, monkeypatch):
    def plante():
        raise RuntimeError("MySQL injoignable")

    monkeypatch.setattr(entraineur.train, "run", plante)
    client.post("/internal/import", json=payload(1))
    with pytest.raises(RuntimeError):
        entraineur.handle(r, calme=1)
    assert r.llen(events.PROCESSING) == 1  # repris au redémarrage
    monkeypatch.setattr(entraineur.train, "run", lambda: False)
    assert entraineur.handle(r, calme=1) == 1
    assert r.llen(events.PROCESSING) == 0


def test_evenement_ecrit_a_la_main(r, monkeypatch):
    """redis-cli LPUSH evenements test : réentraînement manuel, même mal formé."""
    runs = []
    monkeypatch.setattr(entraineur.train, "run", lambda: runs.append(1) or False)
    r.lpush(events.READY, "test")
    assert entraineur.handle(r, calme=1) == 1 and runs == [1]


def test_lot_abandonne_apres_trois_reprises(r, monkeypatch):
    """Lot qui fait planter l'entraîneur à chaque fois (mémoire dépassée) : pas de boucle sans fin."""
    runs = []
    monkeypatch.setattr(entraineur.train, "run", lambda: runs.append(1) or False)
    r.rpush(events.PROCESSING, "lot-qui-plante")
    r.set(events.ATTEMPTS, entraineur.MAX_REPRISES)  # déjà repris 3 fois
    r.lpush(events.READY, "suivant")
    assert entraineur.handle(r, calme=1) == 1  # seul le nouvel événement
    assert runs == [1] and not r.exists(events.PROCESSING, events.ATTEMPTS)
