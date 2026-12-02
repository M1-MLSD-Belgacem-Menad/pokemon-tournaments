import io
import json
import os
import urllib.error

import pytest
from fastapi.testclient import TestClient

os.environ.setdefault("TOURNAMENT_API_URL", "http://api")
os.environ.setdefault("USER_API_URL", "http://users")

from app import main

client = TestClient(main.app)

TOURNAMENT = {
    "id": 1,
    "name": "VGC Test Cup",
    "date": "2026-10-13",
    "format": "M-C",
    "source": "scraped",
    "source_url": "https://play.limitlesstcg.com/tournament/abc",
    "player_count": 92,
    "standings": [
        {
            "placement": 1,
            "player": "KimPkm",
            "country": "JP",
            "wins": 10,
            "losses": 0,
            "ties": 0,
            "team": [
                {
                    "name": "Staraptor",
                    "sprite": "https://raw.githubusercontent.com/PokeAPI/sprites/master/sprites/pokemon/398.png",
                    "item": "Staraptite",
                    "ability": "Intimidate",
                    "types": ["normal", "flying"],
                    "moves": [
                        {
                            "name": "Brave Bird",
                            "type": "flying",
                            "category": "physical",
                            "power": 120,
                        },
                        {
                            "name": "Close Combat",
                            "type": None,  # pas encore enrichie par PokéAPI
                            "category": None,
                            "power": None,
                        },
                        {
                            "name": "Tailwind",
                            "type": "flying",
                            "category": "status",
                            "power": None,
                        },
                    ],
                },
                {
                    "name": "Indeedee ♀",
                    "item": None,
                    "ability": None,
                    "types": [],
                    "moves": [],
                },
            ],
        }
    ],
    "matches": [],
}


class FakeResponse(io.BytesIO):
    status = 200


ENTRY = {  # listes du formulaire de saisie (formats connus, Pokémon légaux du format)
    "http://api/api/formats": [{"code": "M-C"}, {"code": "M-B"}],
    "http://api/api/formats/M-C/legal-pokemon": ["Pikachu", "Onix"],
    "http://api/api/formats/M-B/legal-pokemon": ["Evoli"],
}


def posts(sent):
    """Les envois avec un corps (POST), sans les GET des listes du formulaire."""
    return [x for x in sent if x[1] is not None]


def fake_urlopen(responses, sent=None):
    """Remplace les appels HTTP aux services : URL -> JSON, (code, JSON) ou code d'erreur.

    Les corps des POST sont ajoutés à `sent` (URL, JSON, en-tête Authorization).
    """

    def urlopen(req, timeout):
        url = req if isinstance(req, str) else req.full_url
        if sent is not None:  # GET simple (URL seule) ou Request avec en-têtes et corps
            data = None if isinstance(req, str) else req.data
            auth = None if isinstance(req, str) else req.get_header("Authorization")
            sent.append((url, json.loads(data) if data is not None else None, auth))
        answer = responses[url]
        code, body = answer if isinstance(answer, tuple) else (200, answer)
        if isinstance(answer, int):
            code, body = answer, {}
        if code >= 400:
            raise urllib.error.HTTPError(
                url, code, "erreur", {}, io.BytesIO(json.dumps(body).encode())
            )
        resp = FakeResponse(json.dumps(body).encode())
        resp.status = code
        return resp

    return urlopen


@pytest.fixture
def api(monkeypatch):
    responses = {
        "http://api/api/tournaments": [TOURNAMENT],
        "http://api/api/tournaments/1?top=16": TOURNAMENT,
        "http://api/api/tournaments/999?top=16": 404,
        "http://api/api/tournaments/500?top=16": 500,
    }
    monkeypatch.setattr(main.urllib.request, "urlopen", fake_urlopen(responses))


def test_liste_avec_lien_vers_le_detail(api):
    resp = client.get("/")
    assert resp.status_code == 200
    assert "VGC Test Cup" in resp.text
    assert 'href="/tournaments/1"' in resp.text
    assert "<strong>92</strong> participations" in resp.text  # chiffres clés


def test_detail_affiche_le_classement_et_l_equipe(api):
    resp = client.get("/tournaments/1")
    assert resp.status_code == 200
    assert "KimPkm" in resp.text
    assert "10-0" in resp.text
    assert "Indeedee ♀" in resp.text
    assert (
        "@ Staraptite" in resp.text
        and "Intimidate" in resp.text
        and "Tailwind" in resp.text
    )
    assert '<span class="type t-flying">Vol</span>' in resp.text  # types en français
    assert "Brave Bird <span" in resp.text and "(Vol, physique, 120)" in resp.text
    assert "(Vol, statut)" in resp.text  # pas de puissance
    assert (
        "Close Combat</li>" in resp.text
    )  # sans détails tant qu'elle n'est pas enrichie
    assert 'src="https://flagcdn.com/w20/jp.png"' in resp.text
    assert '<li class="p1">' in resp.text  # médaille d'or du 1er
    assert '<div class="mon t-normal">' in resp.text  # carte teintée par le 1er type
    assert resp.text.count('class="sprite"') == 1  # Indeedee n'a pas de sprite
    assert resp.text.count('class="sprite mon-sprite"') == 1  # idem dans le détail
    assert '<ol class="podium">' in resp.text  # le 1er est mis en avant en carte
    assert '<ol class="standings">' not in resp.text  # personne d'autre
    assert (
        "Les plus joués du top 1" in resp.text and "<strong>100 %</strong>" in resp.text
    )


def test_usage_compte_les_equipes_connues():
    mon = lambda n: {"name": n, "sprite": None}
    standings = [
        {"team": [mon("Incineroar"), mon("Rillaboom")]},
        {"team": [mon("Incineroar")]},
        {"team": []},  # équipe non publiée : ignorée
        {},  # sans clé team
    ]
    u = main.usage(standings)
    assert u["teams"] == 2
    assert u["top"] == [
        {"name": "Incineroar", "sprite": None, "pct": 100},
        {"name": "Rillaboom", "sprite": None, "pct": 50},
    ]
    assert main.usage([{"team": []}]) == {"teams": 0, "top": []}
    # doublon dans une équipe compté une fois ; premier sprite connu conservé
    doublon = [{"team": [mon("Urshifu") | {"sprite": "u.png"}, mon("Urshifu")]}]
    assert main.usage(doublon)["top"] == [
        {"name": "Urshifu", "sprite": "u.png", "pct": 100}
    ]


def test_podium_puis_suite_du_classement(monkeypatch):
    premier = TOURNAMENT["standings"][0]
    cinq = [premier | {"placement": i, "player": f"J{i}"} for i in range(1, 5)]
    abandon = premier | {"placement": None, "player": "Abandon", "team": []}
    data = TOURNAMENT | {"standings": [*cinq, abandon]}
    responses = {"http://api/api/tournaments/1?top=16": data}
    monkeypatch.setattr(main.urllib.request, "urlopen", fake_urlopen(responses))
    html = client.get("/tournaments/1").text
    podium, suite = html.split('<ol class="standings">')
    assert all(f"<strong>J{i}</strong>" in podium for i in (1, 2, 3))
    assert "<strong>J4</strong>" in suite and "<strong>Abandon</strong>" in suite
    assert '<img class="sprite big"' in podium and "<small>Staraptite</small>" in podium
    assert '<img class="sprite big"' not in suite  # cartes réservées au podium
    assert "Les plus joués du top 5 (4 équipes publiées)" in html


def test_equipe_absente_est_signalee(monkeypatch):
    sans_equipe = TOURNAMENT | {
        "standings": [TOURNAMENT["standings"][0] | {"team": []}]
    }
    responses = {"http://api/api/tournaments/1?top=16": sans_equipe}
    monkeypatch.setattr(main.urllib.request, "urlopen", fake_urlopen(responses))
    html = client.get("/tournaments/1").text
    assert "équipe non publiée" in html
    assert "<details" not in html  # rien à déplier


def test_joueur_sans_place_ne_plante_pas(monkeypatch):
    abandon = TOURNAMENT | {
        "standings": [TOURNAMENT["standings"][0] | {"placement": None}]
    }
    responses = {"http://api/api/tournaments/1?top=16": abandon}
    monkeypatch.setattr(main.urllib.request, "urlopen", fake_urlopen(responses))
    assert client.get("/tournaments/1").status_code == 200


def test_menu_marque_la_page_courante(api):
    assert '<a href="/" aria-current="page">' in client.get("/tournaments/1").text
    assert '<a href="/builder" aria-current="page">' not in client.get("/").text


def test_tournoi_inconnu_renvoie_404(api):
    resp = client.get("/tournaments/999")
    assert resp.status_code == 404
    assert "Page introuvable" in resp.text  # page du site, pas du JSON
    assert 'href="/"' in resp.text


def test_page_inconnue_affiche_la_page_d_erreur():
    resp = client.get("/nimporte-quoi")
    assert resp.status_code == 404 and "Page introuvable" in resp.text
    resp = client.get("/tournaments/abc")  # identifiant non numérique
    assert resp.status_code == 422 and "pas le bon format" in resp.text
    resp = client.get("/logout")  # POST seulement : l'en-tête Allow est gardé
    assert resp.status_code == 405 and resp.headers["allow"] == "POST"


def test_erreur_de_l_api_renvoie_502(api):
    assert client.get("/tournaments/500").status_code == 502


def test_api_injoignable_renvoie_503(monkeypatch):
    def down(url, timeout):
        raise urllib.error.URLError("connexion refusée")

    monkeypatch.setattr(main.urllib.request, "urlopen", down)
    resp = client.get("/")
    assert resp.status_code == 503 and "ne répond pas" in resp.text


def test_internal_not_served():
    # L'Ingress envoie tout ce qui n'est pas /api au frontend : /internal/ doit y finir en 404.
    assert client.post("/internal/import", json={}).status_code == 404


@pytest.fixture
def sent(monkeypatch):
    """Services utilisateurs et tournois simulés ; renvoie la liste des POST envoyés."""
    sent = []
    responses = {
        "http://users/api/auth/login": (
            200,
            {"access_token": "jeton", "token_type": "bearer"},
        ),
        "http://users/api/auth/register": (201, {"id": 1}),
        "http://api/api/tournaments": (201, {"id": 42}),
    } | ENTRY
    monkeypatch.setattr(main.urllib.request, "urlopen", fake_urlopen(responses, sent))
    return sent


@pytest.mark.parametrize("proto, secure", [(None, False), ("https", True)])
def test_connexion_pose_un_cookie_httponly(sent, proto, secure):
    headers = {"X-Forwarded-Proto": proto} if proto else {}
    resp = client.post(
        "/login",
        data={"username": "sacha", "password": "pikachu123"},
        headers=headers,
        follow_redirects=False,
    )
    assert resp.status_code == 303
    cookie = resp.headers["set-cookie"]
    assert (
        "token=jeton" in cookie
        and "HttpOnly" in cookie
        and "samesite=lax" in cookie.lower()
    )
    assert ("Secure" in cookie) == secure  # Secure seulement derrière l'Ingress HTTPS


def test_deconnexion_efface_le_cookie_secure():
    resp = client.post(
        "/logout", headers={"X-Forwarded-Proto": "https"}, follow_redirects=False
    )
    cookie = resp.headers["set-cookie"]
    assert 'token=""' in cookie and "Max-Age=0" in cookie and "Secure" in cookie


def test_mauvais_mot_de_passe_affiche_l_erreur(monkeypatch):
    responses = {
        "http://users/api/auth/login": (401, {"detail": "identifiants invalides"})
    }
    monkeypatch.setattr(main.urllib.request, "urlopen", fake_urlopen(responses))
    resp = client.post("/login", data={"username": "sacha", "password": "x"})
    assert resp.status_code == 401
    assert "identifiants invalides" in resp.text


def test_inscription_puis_connexion(sent):
    resp = client.post(
        "/register",
        data={"username": "sacha", "email": "s@x.fr", "password": "pikachu123"},
        headers={"X-Forwarded-Proto": "https"},
        follow_redirects=False,
    )
    assert resp.status_code == 303
    assert "Secure" in resp.headers["set-cookie"]
    assert [url for url, _, _ in sent] == [
        "http://users/api/auth/register",
        "http://users/api/auth/login",
    ]


def test_saisie_sans_connexion_redirige():
    fresh = TestClient(main.app)
    assert (
        fresh.get("/tournaments/new", follow_redirects=False).headers["location"]
        == "/login"
    )


def test_saisie_propose_formats_et_pokemon_legaux(sent):
    c = TestClient(main.app, cookies={"token": "jeton"})
    html = c.get("/tournaments/new").text
    assert '<select name="format"' in html
    assert "<option selected>M-C</option><option>M-B</option>" in html
    assert (
        '<datalist id="pokemon"><option value="Pikachu"><option value="Onix">' in html
    )
    assert 'name="mon_1_1" list="pokemon"' in html


def test_saisie_en_erreur_garde_le_format_choisi(monkeypatch):
    responses = {
        "http://api/api/tournaments": (422, {"detail": "Pokémon inconnus : Evoli"}),
    } | ENTRY
    monkeypatch.setattr(main.urllib.request, "urlopen", fake_urlopen(responses))
    form = {
        "name": "Club",
        "date": "2026-10-12",
        "format": "M-B",
        "detail_level": "top16",
        "player_1": "Ash",
    }
    resp = TestClient(main.app, cookies={"token": "jeton"}).post(
        "/tournaments/new", data=form
    )
    assert resp.status_code == 422 and "Pokémon inconnus" in resp.text
    assert "<option selected>M-B</option>" in resp.text
    assert '<option value="Evoli">' in resp.text


def test_saisie_envoie_les_lignes_remplies_avec_le_jeton(sent):
    c = TestClient(main.app, cookies={"token": "jeton"})
    assert "Joueur 16" in c.get("/tournaments/new").text  # 16 lignes
    form = {
        "name": "Club",
        "date": "2026-10-12",
        "format": "M-C",
        "detail_level": "top16",
        "player_1": "Ash",
        "mon_1_1": "Pikachu",
        "mon_1_2": " ",
        "player_2": "Misty",
    }
    resp = c.post("/tournaments/new", data=form, follow_redirects=False)
    assert resp.headers["location"] == "/tournaments/42"
    _, data, auth = posts(sent)[0]
    assert auth == "Bearer jeton"
    assert data["standings"] == [
        {"placement": 1, "player": "Ash", "team": ["Pikachu"]},
        {"placement": 2, "player": "Misty", "team": []},
    ]


def test_vainqueur_seul_n_envoie_que_la_ligne_1(sent):
    c = TestClient(main.app, cookies={"token": "jeton"})
    form = {
        "name": "C",
        "date": "2026-10-12",
        "format": "M-C",
        "detail_level": "winner",
    }
    c.post(
        "/tournaments/new",
        data=form | {"player_1": "Ash", "player_2": "Misty"},
        follow_redirects=False,
    )
    assert [s["player"] for s in posts(sent)[0][1]["standings"]] == ["Ash"]


def test_erreur_de_validation_reaffiche_le_formulaire(monkeypatch):
    error = {
        "detail": [{"msg": "Value error, les places doivent se suivre à partir de 1"}]
    }
    responses = {"http://api/api/tournaments": (422, error)} | ENTRY
    monkeypatch.setattr(main.urllib.request, "urlopen", fake_urlopen(responses))
    c = TestClient(main.app, cookies={"token": "jeton"})
    form = {
        "name": "Club",
        "date": "2026-10-12",
        "format": "M-C",
        "detail_level": "top16",
    }
    resp = c.post("/tournaments/new", data=form | {"player_2": "Misty"})
    assert resp.status_code == 422
    assert "les places doivent se suivre" in resp.text
    assert 'value="Misty"' in resp.text  # la saisie n'est pas perdue


def test_pokemon_inconnu_affiche_le_message_de_l_api(monkeypatch):
    error = {"detail": "Pokémon inconnus : Evoli"}
    responses = {"http://api/api/tournaments": (422, error)} | ENTRY
    monkeypatch.setattr(main.urllib.request, "urlopen", fake_urlopen(responses))
    c = TestClient(main.app, cookies={"token": "jeton"})
    form = {
        "name": "Club",
        "date": "2026-10-12",
        "format": "M-C",
        "detail_level": "winner",
        "player_1": "Ash",
        "mon_1_1": "Evoli",
    }
    resp = c.post("/tournaments/new", data=form)
    assert resp.status_code == 422
    assert "Pokémon inconnus : Evoli" in resp.text


def test_jeton_expire_garde_la_saisie(monkeypatch):
    responses = {
        "http://api/api/tournaments": (401, {"detail": "jeton invalide"})
    } | ENTRY
    monkeypatch.setattr(main.urllib.request, "urlopen", fake_urlopen(responses))
    c = TestClient(main.app, cookies={"token": "vieux"})
    form = {
        "name": "C",
        "date": "2026-10-12",
        "format": "M-C",
        "detail_level": "winner",
        "player_1": "A",
    }
    resp = c.post("/tournaments/new", data=form, follow_redirects=False)
    assert resp.status_code == 401
    assert "Session expirée" in resp.text and 'value="A"' in resp.text


def test_pokemon_sans_joueur_refuse(sent):
    c = TestClient(main.app, cookies={"token": "jeton"})
    form = {"name": "C", "date": "2026-10-12", "format": "M-C", "detail_level": "top16"}
    resp = c.post(
        "/tournaments/new", data=form | {"player_1": "Ash", "mon_2_1": "Onix"}
    )
    assert resp.status_code == 422
    assert "ligne 2" in resp.text
    assert not [u for u, *_ in sent if u.endswith("/api/tournaments")]  # rien envoyé


def test_formulaire_d_un_autre_site_refuse(sent):
    resp = client.post(
        "/login",
        data={"username": "pirate", "password": "x" * 8},
        headers={"Origin": "http://autre-site.example"},
    )
    assert resp.status_code == 403
    assert sent == []


def test_message_d_erreur_avec_la_ligne():
    body = {
        "detail": [{"loc": ["body", "standings", 2, "team", 0], "msg": "trop long"}]
    }
    assert main.error_message(body) == "ligne 3 : trop long"


@pytest.fixture
def stats_api(monkeypatch):
    sent = []
    q = "format=F1&pokemon=X&pokemon=Y"
    responses = {
        "http://api/api/formats": [{"code": "F1", "name": "F1", "tournaments": 3}],
        "http://api/api/formats/F1/legal-pokemon": ["X", "Y", "Z"],
        f"http://api/api/stats/pokemon?{q}": [
            {
                "pokemon": "X",
                "teams": 2,
                "wins": 5,
                "losses": 1,
                "winrate": 0.8333,
                "ci_low": 0.4365,
                "ci_high": 0.9699,
                "low_data": True,
            },
            {"pokemon": "Y", "teams": 2, "wins": 2, "losses": 3, "winrate": 0.4},
        ],
        f"http://api/api/stats/combinations?{q}": [
            {
                "pokemon1": "X",
                "pokemon2": "Y",
                "teams": 1,
                "wins": 3,
                "losses": 0,
                "winrate": 1.0,
            }
        ],
        "http://api/api/stats/matchups/batch?format=F1&pokemon=X&pokemon=Y&limit=5": {
            "X": [
                {"opponent": "Z", "games": 5, "wins": 5, "losses": 0, "winrate": 1.0}
            ],
            "Y": [],
        },
        "http://api/api/pokemon?pokemon=X&pokemon=Y": [
            {
                "name": "X",
                "types": ["water"],
                "sprite": "https://raw.githubusercontent.com/PokeAPI/sprites/master/sprites/pokemon/1.png",
                "stats": dict(
                    zip(["hp", "atk", "def", "spa", "spd", "spe"], [1, 2, 3, 4, 5, 6])
                ),
            },
            {"name": "Y", "types": [], "stats": None},
        ],
        "http://api/api/teams": [
            {"id": 1, "name": "Ma team", "format": "F1", "pokemon": ["X", "Y"]}
        ],
        f"http://api/api/suggestions?{q}": [
            {
                "pokemon": "Z",
                "sprite": None,
                "score": -1.2,
                "close_teams": 14,
                "close_of": 25,
                "partners": [
                    {
                        "partner": "X",
                        "teams": 4,
                        "share": 0.4,
                        "wins": 9,
                        "losses": 3,
                        "winrate": 0.75,
                        "ci_low": 0.4677,
                        "ci_high": 0.9111,
                        "low_data": True,
                    },
                    {
                        "partner": "Y",
                        "teams": 0,
                        "share": 0.0,
                        "wins": 0,
                        "losses": 0,
                        "winrate": None,
                    },
                ],
            }
        ],
        f"http://api/api/archetypes/match?{q}": {
            "archetype": {
                "name": "X / Y",
                "divers": False,
                "teams": 120,
                "share": 0.0812,
                "winrate": 0.531,
                "ci_low": 0.51,
                "ci_high": 0.55,
                "low_data": False,
                "top_cut_rate": 0.1766,
                "top_cut_low": 0.14,
                "top_cut_high": 0.21,
                "pokemon": [
                    {"pokemon": "X", "sprite": None, "share": 1.0},
                    {"pokemon": "Z", "sprite": None, "share": 0.62},
                ],
            },
            "runner_up": {"name": "Y / Z", "divers": False},
            "indicative": True,
        },
        f"http://api/api/similar-teams?{q}": [
            {
                "player": "Ash",
                "tournament_id": 7,
                "tournament": "Cup",
                "date": "2026-11-01",
                "placement": 2,
                "wins": 6,
                "losses": 1,
                "similarity": 0.3333,
                "pokemon": ["A", "B", "C", "D", "X", "Y"],
            }
        ],
    }
    monkeypatch.setattr(main.urllib.request, "urlopen", fake_urlopen(responses, sent))
    return responses, sent


def test_builder_sans_selection_liste_les_legaux(stats_api):
    resp = client.get("/builder")
    assert resp.status_code == 200
    assert "3 Pokémon légaux" in resp.text
    assert resp.text.count("<option>Z</option>") == 6  # 6 cases


def test_builder_affiche_les_winrates(stats_api):
    resp = TestClient(main.app).get(
        "/builder", params={"format": "F1", "p": ["X", "Y", "", "X"]}
    )
    assert "83,3 %" in resp.text and "X + Y" in resp.text and "100,0 %" in resp.text
    assert "Z 100,0 % (5)" in resp.text  # matchup
    assert '<td class="num strong rate" style="--w: 83.3">83,3 %</td>' in resp.text
    assert (
        '<td class="num strong rate low" style="--w: 40.0">40,0 %</td>' in resp.text
    )  # < 50 % : jauge rouge
    assert '<span class="type t-water">Eau</span>' in resp.text
    assert '<td class="num strong">21</td>' in resp.text  # total des statistiques de X
    assert '<a href="/pokemon/X?format=F1">X</a>' in resp.text  # lien vers la fiche
    assert "pas encore chargées depuis PokéAPI" in resp.text  # Y
    assert resp.text.count('class="sprite"') == 1  # X ; Y n'a pas de sprite
    assert '<li class="mon t-water">' in resp.text  # carte de X dans « Mon équipe »
    assert '<li class="mon">' in resp.text  # Y, sans type connu : pas de teinte
    assert "Se connecter" in resp.text  # pas connecté : pas d'enregistrement


def test_builder_un_seul_appel_pour_les_matchups(stats_api):
    client.get("/builder", params={"format": "F1", "p": ["X", "Y"]})
    urls = [url for url, _, _ in stats_api[1] if "/stats/matchups" in url]
    assert urls == [
        "http://api/api/stats/matchups/batch?format=F1&pokemon=X&pokemon=Y&limit=5"
    ]


def test_builder_fiabilite_et_suggestions(stats_api):
    resp = client.get("/builder", params={"format": "F1", "p": ["X", "Y"]})
    assert (
        '44–97 %</span> <span class="tag low-data">peu de données</span>' in resp.text
    )
    assert "Joué avec X dans <strong>40 %</strong> de ses équipes." in resp.text
    assert (
        'Ensemble : 75 % de victoires <span class="ci" title="intervalle de confiance à 95 %">47–91 %</span>'
        ' <span class="tag low-data">peu de données</span>' in resp.text
    )
    assert (
        "les 25 équipes de tournoi les plus proches" in resp.text
        and "Modèle :" not in resp.text
    )
    assert 'href="/builder?format=F1&amp;p=X&amp;p=Y&amp;p=Z">Ajouter Z' in resp.text
    assert 'href="/versus?format=F1&amp;a=X&amp;a=Y"' in resp.text


def test_builder_sans_suggestions_si_l_api_echoue(stats_api):
    stats_api[0]["http://api/api/suggestions?format=F1&pokemon=X&pokemon=Y"] = 502
    resp = client.get("/builder", params={"format": "F1", "p": ["X", "Y"]})
    assert resp.status_code == 200 and "Pokémon à ajouter" not in resp.text


def test_face_a_face(stats_api):
    stats_api[0]["http://api/api/predict?format=F1&a=X&b=Y&b=Z"] = {
        "probability": 0.62,
        "pokemon": [
            {"pokemon": "Y", "side": "b", "weight": -0.4, "known": True},
            {"pokemon": "X", "side": "a", "weight": 0.1, "known": True},
            {"pokemon": "Z", "side": "b", "weight": 0, "known": False},
        ],
        "model": {
            "trained_at": "2026-11-10T07:00:00",
            "train_matches": 900,
            "test_matches": 200,
            "c": 0.1,
            "log_loss": 0.671,
            "brier": 0.239,
            "accuracy": 0.58,
            "elo_log_loss": 0.665,
            "delta_low": -0.012,
            "delta_high": -0.001,
            "teams_help": True,
        },
    }
    resp = client.get(
        "/versus", params={"format": "F1", "a": ["X", "W"], "b": ["Y", "Z"]}
    )
    assert (
        "À niveau de joueur égal, ton équipe a <strong>62,0 %</strong> de chances"
        in resp.text
    )
    assert (
        '<strong class="up">-0,40</strong>' in resp.text
    )  # poids négatif chez l'adversaire : bon pour moi
    assert "jamais vu en match" in resp.text
    assert (
        "log-loss 0,671 avec les équipes, 0,665 avec le niveau des joueurs seul, 0,693"
        in resp.text
    )
    assert "entre -0,012 et -0,001" in resp.text
    assert "pas d'effet mesurable" not in resp.text
    stats_api[0]["http://api/api/predict?format=F1&a=X&b=Y&b=Z"]["model"][
        "teams_help"
    ] = False
    resp = client.get("/versus", params={"format": "F1", "a": "X", "b": ["Y", "Z"]})
    assert "la composition des équipes n'a pas d'effet mesurable" in resp.text


def test_face_a_face_sans_modele(stats_api):
    stats_api[0]["http://api/api/predict?format=F1&a=X&b=Y"] = 404
    resp = client.get("/versus", params={"format": "F1", "a": "X", "b": "Y"})
    assert resp.status_code == 200 and "pas encore entraîné" in resp.text
    assert "SCRAPE_LIMIT=40 ./demo.sh compose" in resp.text  # charger plus de tournois


def test_builder_connecte_montre_mes_equipes(stats_api):
    c = TestClient(main.app, cookies={"token": "jeton"})
    resp = c.get("/builder", params={"format": "F1", "p": ["X", "Y"]})
    assert "Enregistrer cette équipe" in resp.text
    assert 'href="/builder?format=F1&amp;p=X&amp;p=Y"' in resp.text
    assert ("http://api/api/teams", None, "Bearer jeton") in stats_api[1]


def test_enregistrer_une_equipe(stats_api):
    responses, sent = stats_api
    responses["http://api/api/teams"] = (201, {"id": 2})
    c = TestClient(main.app, cookies={"token": "jeton"})
    resp = c.post(
        "/builder/save",
        data={"format": "F1", "p": ["X", "Y"], "name": "Ma team"},
        follow_redirects=False,
    )
    assert resp.status_code == 303
    assert resp.headers["location"] == "/builder?format=F1&p=X&p=Y&saved=1"
    assert sent[-1][1] == {"name": "Ma team", "format": "F1", "pokemon": ["X", "Y"]}
    assert sent[-1][2] == "Bearer jeton"


def test_equipe_illegale_affiche_l_erreur(stats_api):
    responses, _ = stats_api
    responses["http://api/api/teams"] = (
        422,
        {"detail": "Pokémon non légaux en F1 : W"},
    )
    c = TestClient(main.app, cookies={"token": "jeton"})
    resp = c.post("/builder/save", data={"format": "F1", "p": ["X", "Y"], "name": "T"})
    assert resp.status_code == 422
    assert "Pokémon non légaux en F1 : W" in resp.text


def test_builder_ignore_les_pokemon_hors_format(stats_api):
    # W n'est pas légal en F1 (choisi dans un autre format) : ni affiché ni demandé à l'API.
    resp = TestClient(main.app).get(
        "/builder", params={"format": "F1", "p": ["X", "W", "Y"]}
    )
    assert resp.status_code == 200
    assert not any("W" in url for url, _, _ in stats_api[1])


def test_drapeau_seulement_pour_un_code_pays():
    flag = main.templates.env.filters["flag"]
    assert flag("FR") == "https://flagcdn.com/w20/fr.png"
    assert flag(None) is None and flag("") is None and flag("1/") is None


FICHE = {
    "name": "Indeedee ♀",
    "types": ["psychic", "normal"],
    "sprite": "https://example.org/876.png",
    "stats": {"hp": 70, "atk": 55, "def": 65, "spa": 95, "spd": 105, "spe": 85},
    "teams": 10,
    "format_teams": 42,
    "usage": 0.25,
    "wins": 30,
    "losses": 20,
    "winrate": 0.6,
    "abilities": [{"name": "Psychic Surge", "share": 1.0}],
    "items": [{"name": "Rocky Helmet", "share": 0.5}],
    "moves": [{"name": "Follow Me", "share": 0.9}],
    "teammates": [{"name": "Kingambit", "share": 0.333, "sprite": None}],
}


@pytest.fixture
def fiche_api(monkeypatch):
    base = "http://api/api/stats/pokemon/"
    responses = {
        "http://api/api/formats": [{"code": "M-C", "tournaments": 3}],
        base + "Indeedee%20%E2%99%80?format=M-C": FICHE,
        base + "Ditto?format=M-C": 404,
    }
    monkeypatch.setattr(main.urllib.request, "urlopen", fake_urlopen(responses))


def test_fiche_pokemon_en_pourcentages(fiche_api):
    resp = client.get("/pokemon/Indeedee ♀")  # format courant par défaut
    assert resp.status_code == 200
    html = resp.text
    assert "<strong>25 %</strong> des 42 équipes" in html
    assert "<strong>60,0 %</strong> (30-20)" in html
    assert (
        '<li style="--pct: 90%"><span>Follow Me</span><strong>90 %</strong></li>'
        in html
    )
    assert '<span class="type t-psychic">Psy</span>' in html
    assert '<div style="--pct: 52.5%"><dt>Déf. Spé.</dt><dd>105</dd></div>' in html
    # coéquipier sans sprite : lien vers sa fiche, arrondi à l'entier
    assert (
        '<a href="/pokemon/Kingambit?format=M-C">Kingambit</a><strong>33 %</strong>'
        in html
    )


def test_fiche_pokemon_jamais_joue(fiche_api):
    resp = client.get("/pokemon/Ditto?format=M-C")
    assert resp.status_code == 404
    assert "n'a été joué dans aucune équipe connue du format M-C" in resp.text


def test_tournoi_lie_vers_les_fiches(api):
    html = client.get("/tournaments/1").text
    assert 'href="/pokemon/Staraptor?format=M-C">Staraptor</a>' in html


def test_fiche_pokemon_donnees_incompletes(monkeypatch):
    vide = FICHE | {"stats": None, "sprite": None, "types": [], "winrate": None}
    vide |= {"items": [], "abilities": [], "teammates": []}
    url = "http://api/api/stats/pokemon/Ditto?format=M-B"
    monkeypatch.setattr(main.urllib.request, "urlopen", fake_urlopen({url: vide}))
    html = client.get("/pokemon/Ditto?format=M-B").text
    assert "winrate inconnu" in html and "aucune donnée" in html
    assert "base-stats" not in html and "mon-sprite" not in html


def test_builder_conseils_visibles_a_chaque_etape(stats_api, monkeypatch):
    vide = client.get("/builder").text
    assert "Choisir un premier Pokémon" in vide
    en_cours = client.get("/builder", params={"format": "F1", "p": ["X", "Y"]}).text
    assert en_cours.index("Pokémon à ajouter") < en_cours.index(
        "Mon équipe"
    )  # sous le formulaire
    assert 'class="button add"' in en_cours  # ajout sans recharger la page
    monkeypatch.setattr(main, "TEAM_SIZE", 2)  # X et Y remplissent l'équipe
    complete = client.get("/builder", params={"format": "F1", "p": ["X", "Y"]}).text
    assert "Équipe complète" in complete and "Pokémon à ajouter" not in complete


def test_feuille_de_style_versionnee():
    html = client.get("/login").text
    assert f'href="{main.STYLE_URL}"' in html and "?v=" in main.STYLE_URL
    assert client.get(main.STYLE_URL).status_code == 200


def test_builder_equipes_proches(stats_api):
    resp = client.get("/builder", params={"format": "F1", "p": ["X", "Y"]}).text
    assert "Joué par <strong>14</strong> des 25 équipes les plus proches" in resp
    assert '<a class="strong" href="/tournaments/7">Cup</a>' in resp
    assert "Ash, 2<sup>e</sup>" in resp and "2 Pokémon en commun" in resp
    assert (
        '<span class="tag shared">X</span>' in resp
        and '<span class="tag">A</span>' in resp
    )


def test_builder_archetype(stats_api):
    resp = client.get("/builder", params={"format": "F1", "p": ["X", "Y"]}).text
    assert "<strong>X / Y</strong>" in resp and "120 équipes, 8 % du format" in resp
    assert (
        "Winrate : <strong>53,1 %</strong>" in resp
        and "Top 8 : <strong>18 %</strong>" in resp
    )
    assert (
        '<span class="tag shared">X 100 %</span>' in resp
        and '<span class="tag">Z 62 %</span>' in resp
    )
    assert "n'est qu'une indication" in resp and "Proche aussi de : Y / Z." in resp


def test_builder_sans_archetypes_propose_plus_de_donnees(stats_api):
    stats_api[0]["http://api/api/archetypes/match?format=F1&pokemon=X&pokemon=Y"] = 404
    resp = client.get("/builder", params={"format": "F1", "p": ["X", "Y"]})
    assert resp.status_code == 200 and "Pas encore d&#39;archétypes" in resp.text
    assert "SCRAPE_LIMIT=40 ./demo.sh compose" in resp.text


def test_builder_sans_archetype_si_l_api_echoue(stats_api):
    stats_api[0]["http://api/api/archetypes/match?format=F1&pokemon=X&pokemon=Y"] = 500
    resp = client.get("/builder", params={"format": "F1", "p": ["X", "Y"]})
    assert resp.status_code == 200 and "Archétype de ton équipe" not in resp.text


def test_builder_pas_d_archetype_net(stats_api):
    url = "http://api/api/archetypes/match?format=F1&pokemon=X&pokemon=Y"
    stats_api[0][url] = {
        "archetype": None,
        "runner_up": {"name": "Y / Z", "divers": False},
        "indicative": False,
    }
    resp = client.get("/builder", params={"format": "F1", "p": ["X", "Y"]}).text
    assert "Pas d'archétype net" in resp and "La plus proche : Y / Z." in resp


@pytest.mark.parametrize("raw", [b"<html>Bad Request</html>", b"[1, 2]"])
def test_erreur_4xx_sans_json_objet(monkeypatch, raw):
    def refuse(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 400, "Bad", {}, io.BytesIO(raw))

    monkeypatch.setattr(main.urllib.request, "urlopen", refuse)
    assert main.api_post("http://api/x", {}) == (400, {"detail": "erreur"})


def test_filtre_fr_virgule_decimale():
    assert main.fr(62.04, 1) == "62,0"
    assert main.fr(83.33, 1) == "83,3"
    assert main.fr(52.4) == "52"
    assert main.fr(-0.0123, 3, True) == "-0,012"
    assert main.fr(0.5, 2, True) == "+0,50"
