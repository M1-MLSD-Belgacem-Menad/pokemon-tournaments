# Architecture

> Ce document décrit l'architecture retenue et livrée (version v1.1.1). Les exigences qu'il satisfait renvoient aux identifiants du [cahier des contraintes](01-cahier-des-contraintes.md) (T-xx, F-xx, E-xx). Les mentions **[Reco]** signalent un choix qui n'est pas exigé par le sujet.

## 1. Vue d'ensemble

![Schéma 1 : architecture logique et protocoles](rapport/schemas/1-architecture.png)

*Schéma 1 : architecture logique et protocoles*

Source Graphviz : [`rapport/schemas/1-architecture.dot`](rapport/schemas/1-architecture.dot).

### Composants

| Composant | Rôle | Exigences couvertes |
|---|---|---|
| `tournament-service` | API REST des tournois, classements, équipes, Pokémon, formats et statistiques. Seul propriétaire du schéma `tournament_db`. | T-01, F-01, F-02, F-04, F-05, F-06, E-03 |
| `user-service` | Inscription, connexion, émission de jetons JWT. Seul propriétaire du schéma `user_db`. | T-07, F-03, E-03 |
| `scraper` | Tâche batch qui récupère les résultats sur les sites sources et les envoie au `tournament-service` par gRPC (enrichissement PokéAPI en REST). Ne touche jamais la base directement. | T-17, E-02, E-03 |
| `entraineur` | Deployment à une réplique, avec l'image du `tournament-service` (`python -m app.entraineur`) : lit les événements `TournoiImporte` de la liste Redis et réentraîne le modèle de matchup et les archétypes, une fois par lot d'imports. Lit et écrit `tournament_db`. | palier 15 |
| `redis` | Redis 8.12 : liste d'événements entre le `tournament-service` et l'`entraineur` ([08-evenements.md](08-evenements.md)). | palier 15 |
| `frontend` | Pages web. N'appelle que les API, sans logique métier. | E-01, B-01 (présentation) |
| Gateway | Point d'entrée unique, routage par préfixe d'URL. | T-06, E-04 |
| MySQL | Persistance, un schéma par service. | T-08, T-14 |

### Choix proposés

- **[Reco] FastAPI + uvicorn** pour les services web Python (`tournament-service`, `user-service`, `frontend`) ; le scraper, quatrième service Python, est un script. C'est le framework déjà maîtrisé dans le TP Car Rental (`main.py`), il génère la documentation OpenAPI/Swagger (E-10) et reste léger.
- **[Reco] Scraper en `CronJob` Kubernetes** plutôt qu'en service permanent : le scraping est une tâche longue et ponctuelle (E-02). Il appelle l'API du `tournament-service` au lieu d'écrire en base, ce qui respecte « un service gère ses propres données » (E-03) et donne un deuxième lien inter-services (T-07).
- **Frontend en Jinja2** (décision du 14/10) : pages HTML rendues côté serveur par un petit service FastAPI, avec CSS. Tout reste en Python, sans second écosystème (Node, build).
- **[Reco] Un seul serveur MySQL, deux schémas, deux comptes** : chaque service a son schéma et un utilisateur MySQL qui n'a de droits que sur celui-ci. On respecte E-03 sans faire tourner deux bases.
- **Événements Redis pour l'entraînement (palier 15, ajouté en 1.1.0).** Le scraping reste un CronJob. Après chaque nouveau tournoi, le `tournament-service` publie `TournoiImporte` dans une liste Redis ; l'`entraineur` la consomme et réentraîne une fois par lot. Une liste Redis suffit pour un seul consommateur, sans Kafka ni RabbitMQ. Détails : [08-evenements.md](08-evenements.md).
- **gRPC pour l'import** (bonus T-02, étape 12) : le scraper envoie chaque tournoi au `tournament-service` par l'appel gRPC `TournamentImporter.Import` (port 50051, interne au cluster). Le contrat typé est `services/tournament-service/app/tournament.proto`, copié à l'identique dans `services/scraper/` (un test le vérifie). Les classes Python sont générées au démarrage par `grpc.protos_and_services`, sans fichier généré à maintenir. La validation (Pydantic) et la transaction sont les mêmes que pour la route REST `/internal/import`, gardée pour les essais via Swagger. L'enrichissement PokéAPI reste en REST. Les routes REST `/internal/*` exigent l'en-tête `X-Internal-Token` (variable `INTERNAL_TOKEN`, Secret `app-secrets`) ; l'appel gRPC `Import` exige le même jeton dans la métadonnée `x-internal-token` (`UNAUTHENTICATED` sinon). La NetworkPolicy limite en plus le port 50051 au scraper, mais elle n'est appliquée qu'avec Calico (ou un autre réseau qui la gère) : le jeton protège même sans.

## 2. API REST

Préfixes routés par la gateway. Les routes en écriture exigent un jeton.

| Méthode | Route | Service | Rôle |
|---|---|---|---|
| GET | `/api/tournaments` | tournament | Liste (filtres : format, dates `date_from` et `date_to`) |
| GET | `/api/tournaments/{id}` | tournament | Détail + classement + équipes |
| POST | `/api/tournaments` | tournament | Saisie d'un tournoi local (F-04), jeton requis ; format et Pokémon déjà connus de la base (422 sinon), sans doublon dans une équipe |
| GET | `/api/pokemon?pokemon=…` | tournament | Types et statistiques de base (PokéAPI) des Pokémon demandés (6 au plus) |
| GET | `/api/formats` | tournament | Formats joués, le plus récent (format courant) en premier |
| GET | `/api/formats/{code}/legal-pokemon` | tournament | Pokémon légaux (F-05) : ceux joués dans les tournois scrapés du format |
| GET | `/api/stats/pokemon` | tournament | Taux d'usage et winrate par Pokémon |
| GET | `/api/stats/combinations` | tournament | Winrate par combinaison (F-06) |
| GET | `/api/stats/matchups` | tournament | Winrate par matchup (F-06), si les données de matchs existent |
| GET | `/api/stats/matchups/batch?format=&pokemon=…` | tournament | Winrate par matchup de plusieurs Pokémon (6 au plus) en un appel : `{nom: lignes}`, utilisé par le créateur d'équipe |
| GET | `/api/model?format=` | tournament | Mesures du modèle de matchs du format (date d'entraînement, log-loss, effet des équipes) |
| GET | `/api/predict?format=&a=…&b=…` | tournament | Probabilité qu'une équipe batte l'autre à niveau de joueur égal |
| GET | `/api/suggestions?format=&pokemon=…` | tournament | Trois Pokémon à ajouter à l'équipe : co-occurrence avec un Pokémon, k plus proches voisins dès deux |
| GET | `/api/similar-teams?format=&pokemon=…` | tournament | Les trois équipes de tournoi les plus proches de l'équipe en cours |
| GET | `/api/archetypes?format=` | tournament | Archétypes du format (winrate, top cut, Pokémon caractéristiques) |
| GET | `/api/archetypes/match?format=&pokemon=…` | tournament | Archétype le plus proche d'une équipe de 1 à 6 Pokémon |
| GET | `/api/stats/pokemon/{nom}?format=` | tournament | Fiche d'un Pokémon : usage, winrate, talents, objets, attaques et coéquipiers les plus joués (part des équipes, de 0 à 1) |
| POST | `/api/teams` | tournament | Enregistrer une équipe construite (étape 3), jeton requis, Pokémon légaux seulement |
| GET | `/api/teams` | tournament | Équipes de l'utilisateur du jeton |
| POST | `/internal/import` | tournament | Import d'un tournoi (même code que l'appel gRPC du scraper), pour les essais ; non exposé par la gateway, jeton `X-Internal-Token` exigé |
| GET / POST | `/internal/enrich/missing`, `/internal/enrich` | tournament | Noms à enrichir, puis données PokéAPI envoyées par le scraper, non exposés, jeton `X-Internal-Token` exigé |
| POST | `/api/auth/register` | user | Inscription |
| POST | `/api/auth/login` | user | Connexion, renvoie un JWT |
| GET | `/api/auth/me` | user | Profil courant |
| GET | `/health` | tournament, user, frontend | Sonde liveness Kubernetes, sans accès à la base |
| GET | `/ready` | tournament, user (le frontend n'a que `/health`) | Sonde readiness : `SELECT 1` sur la base, 503 si elle ne répond pas |

**[Reco] Authentification** : le `user-service` signe un JWT (bibliothèque PyJWT) avec une clé stockée dans un Secret Kubernetes. Le `tournament-service` vérifie la signature avec la même clé, sans appel réseau. Mots de passe hachés avec `bcrypt`.

## 3. Schéma de base de données évolutif

Format de jeu : **VGC (combat en double), règlement en vigueur** (décision du 14/10). Le schéma suit l'enrichissement progressif de F-02. **[Reco]** Chaque évolution est un fichier SQL numéroté dans le service qui possède le schéma (`services/tournament-service/migrations/001_*.sql`, `002_*.sql`…) appliqué au démarrage par un petit script qui tient une table `schema_version`. C'est une vingtaine de lignes, plus simple qu'Alembic et suffisant pour ce projet.

### `tournament_db`, version 1 (étape 1, noms uniquement)

Version simplifiée du schéma de départ. Le fichier appliqué, `001_init.sql`, a en plus `player.source_id`, `standing.ties` et `game_match.phase`, l'unicité d'un joueur par tournoi, et déclare les clés étrangères au niveau de la table (InnoDB ignore les `REFERENCES` en ligne).

```sql
CREATE TABLE format (
  id          INT AUTO_INCREMENT PRIMARY KEY,
  code        VARCHAR(50)  NOT NULL UNIQUE,   -- ex. identifiant du règlement
  name        VARCHAR(100) NOT NULL,
  is_current  BOOLEAN      NOT NULL DEFAULT FALSE
);

CREATE TABLE pokemon (
  id    INT AUTO_INCREMENT PRIMARY KEY,
  name  VARCHAR(100) NOT NULL UNIQUE
);

CREATE TABLE player (
  id       INT AUTO_INCREMENT PRIMARY KEY,
  name     VARCHAR(100) NOT NULL,
  country  CHAR(2)
);

CREATE TABLE tournament (
  id            INT AUTO_INCREMENT PRIMARY KEY,
  name          VARCHAR(200) NOT NULL,
  date          DATE         NOT NULL,
  format_id     INT          NOT NULL REFERENCES format(id),
  source        ENUM('scraped','local') NOT NULL,
  source_url    VARCHAR(500) UNIQUE,          -- évite les doublons au re-scraping
  player_count  INT
);

CREATE TABLE standing (
  id             INT AUTO_INCREMENT PRIMARY KEY,
  tournament_id  INT NOT NULL REFERENCES tournament(id) ON DELETE CASCADE,
  player_id      INT NOT NULL REFERENCES player(id),
  placement      INT,                          -- NULL : abandon (migration 002)
  wins           INT,
  losses         INT,
  UNIQUE (tournament_id, placement)             -- supprimé en 011 (places partagées)
);

-- Tous les matchs du tournoi (décision du 14/10 : tous les joueurs sont enregistrés, le top 16 seul est affiché)
CREATE TABLE game_match (
  id             INT AUTO_INCREMENT PRIMARY KEY,
  tournament_id  INT NOT NULL REFERENCES tournament(id) ON DELETE CASCADE,
  round          INT NOT NULL,
  player1_id     INT NOT NULL REFERENCES player(id),
  player2_id     INT REFERENCES player(id),          -- NULL si bye
  winner_id      INT REFERENCES player(id)           -- NULL si nul
);

CREATE TABLE team_pokemon (
  id           INT AUTO_INCREMENT PRIMARY KEY,
  standing_id  INT NOT NULL REFERENCES standing(id) ON DELETE CASCADE,
  slot         TINYINT NOT NULL CHECK (slot BETWEEN 1 AND 6),
  pokemon_id   INT NOT NULL REFERENCES pokemon(id),
  UNIQUE (standing_id, slot)
);
```

### Évolutions

| Version | Étape | Changement |
|---|---|---|
| 002 | Tous les joueurs | `standing.placement` devient facultatif : les abandons sont enregistrés sans place (décision du 14/10) |
| 003 | Types | `type(id, name)`, `pokemon_type(pokemon_id, type_id, slot)` (1 ou 2 types), chargés depuis PokéAPI |
| 004 | Attaques | `move(id, name)`, `team_pokemon_move(team_pokemon_id, move_id, slot 1-4)` ; `type_id`, `category`, `power` ajoutés en 007, après la création de `move` |
| 005 | Talents | `ability(id, name)`, colonne `team_pokemon.ability_id` (nullable) |
| 006 | Objets | `item(id, name)`, colonne `team_pokemon.item_id` (nullable) |
| 007 | Statistiques | `pokemon_stats(pokemon_id, hp, atk, def, spa, spd, spe)`, et colonnes `move.type_id`, `category`, `power`, depuis PokéAPI |
| 008 | Étape 2 | `tournament.created_by` (id utilisateur, sans clé étrangère car il vit dans `user_db`), `tournament.detail_level ENUM('winner','top16')` |
| 009 | Étape 3 | `saved_team(id, user_id, name, format_id)`, `saved_team_pokemon(saved_team_id, slot, pokemon_id)` ; les Pokémon légaux sont calculés (décision 6), pas stockés |
| 010 | Sprites | `pokemon_stats.sprite_url` (image PokéAPI) ; une espèce sans sprite est redemandée au prochain enrichissement |
| 011 | Places partagées | Suppression de `UNIQUE (tournament_id, placement)` : en élimination directe, plusieurs joueurs ont la même place (deux 3es, quatre 5es) |
| 012 | Modèle de matchs | `matchup_model(format_id, trained_at, train_matches, test_matches, log_loss, brier, accuracy…)` et `matchup_weight(format_id, pokemon_id, weight, matches)` |
| 013 | Modèle en deux étages | Ajoute à `matchup_model` les mesures du niveau seul (`elo_log_loss`), l'intervalle de l'effet des équipes (`delta_low`, `delta_high`) et `test_tournaments` ; vide le modèle existant, recréé par le prochain entraînement |
| 014 | Archétypes | `archetype(format_id, name, divers, teams, wins, losses, top_teams, top_cut)` et `archetype_weight(archetype_id, pokemon_id, weight, share)` |

Les colonnes ajoutées aux tables de données après la v1 sont **nullables**, pour que les données déjà scrapées restent valides ; les tables du modèle (012 à 014) sont recalculées après chaque lot d'imports.

### `user_db`

```sql
CREATE TABLE app_user (
  id             INT AUTO_INCREMENT PRIMARY KEY,
  username       VARCHAR(50)  NOT NULL UNIQUE,
  email          VARCHAR(255) NOT NULL UNIQUE,
  password_hash  VARCHAR(255) NOT NULL,
  created_at     TIMESTAMP    NOT NULL DEFAULT CURRENT_TIMESTAMP
);
```

### Calcul des statistiques (F-06)

- **Winrate d'un Pokémon** : somme des victoires / somme des matchs des joueurs qui l'ont joué (`standing.wins`, `standing.losses`). Disponible dès la v1 si la source donne le bilan.
- **Winrate d'une combinaison** : même calcul, groupé par paire de Pokémon de la même équipe (auto-jointure sur `team_pokemon`). Une combinaison = une **paire** de Pokémon (décision du 14/10, option la plus simple).
- **Winrate par matchup** : à partir de `game_match`, on compare l'équipe du vainqueur et celle du perdant (Pokémon contre Pokémon). Tous les joueurs et tous les matchs du tournoi sont enregistrés, pour que les winrates ne viennent pas que des joueurs qui ont gagné. Seuls les matchs dont les deux joueurs ont publié leur équipe comptent.
- **[Reco]** Calcul en SQL (requêtes ou vues) à la demande. Une table de cache ne se justifie que si c'est mesurablement lent.
- **Fiabilité** : chaque winrate est accompagné d'un intervalle de confiance de Wilson à 95 %, d'une version lissée (prior Beta(5, 5)) et d'un drapeau « peu de données » sous 30 matchs.
- **Modèle de matchup** : par format, le niveau des joueurs (Elo) en décalage fixe puis un poids par Pokémon (régression logistique écrite avec NumPy et SciPy), entraîné par l'`entraineur` après chaque lot d'imports (même image que le `tournament-service`) et stocké dans `matchup_model` et `matchup_weight` (migrations 012 et 013). L'API prédit en additionnant les poids. Les suggestions du créateur viennent de la co-occurrence des Pokémon dans les équipes du format avec un seul Pokémon choisi, puis des 25 équipes de tournoi les plus proches (k plus proches voisins) dès deux Pokémon. Détails : [07-apprentissage.md](07-apprentissage.md).

## 4. Flux de données

### Scraping (étape 1)

1. Le CronJob lance `scraper` chaque jour à 6 h, heure de Paris.
2. Le scraper liste les tournois VGC récents sur la source (les `SCRAPE_LIMIT` derniers). Ceux déjà importés sont ignorés par l'import lui-même, qui est idempotent sur `source_url`.
3. Pour chaque tournoi listé, il extrait tous les joueurs (classés et abandons), leurs équipes et tous les matchs, normalise les noms de Pokémon, puis l'envoie par gRPC (`TournamentImporter.Import`, port 50051).
4. Le `tournament-service` valide les données (Pydantic), crée les Pokémon et joueurs inconnus, et écrit le tout **dans une seule transaction**.

**Source et règles de scraping** (choix du 14/10) : l'API JSON publique de play.limitlesstcg.com (`/tournaments?game=VGC`, `/tournaments/{id}/details`, `/standings`, `/pairings`), plus stable que du HTML, donc `requests` seul. Source de secours si besoin : limitlessvgc.com (HTML, tournois officiels). Délai d'une seconde entre requêtes, `User-Agent` explicite et, après un 429, une nouvelle tentative au bout du délai de `Retry-After` ; jamais de requête réelle pendant les tests, qui utilisent des réponses enregistrées dans `tests/fixtures/`. Les parseurs `parse_standings()` et `parse_pairings()` sont des fonctions pures, testables hors réseau. Côté `/pairings` : `player2` absent = bye, `winner` = 0 nul, -1 double défaite (vérifié sur une vraie réponse). Depuis la version 1.0.1, un match sans `player1` mais avec `player2` est le même bye (joueur seul), et un match sans aucun joueur est ignoré.

### Enrichissement des Pokémon

Décision du 14/10 : source la plus simple. La commande `python scraper.py enrich`, aussi lancée à la fin de chaque scraping, demande au `tournament-service` les Pokémon sans statistiques et les attaques sans catégorie (`GET /internal/enrich/missing`), les cherche sur l'API publique PokéAPI, puis envoie types, statistiques de base, sprite, et type, catégorie et puissance des attaques (`POST /internal/enrich`). Le sprite n'est accepté que s'il vient du dépôt `raw.githubusercontent.com/PokeAPI/sprites`, car il est affiché tel quel dans une balise `<img>`. Les drapeaux des joueurs viennent du code pays de Limitless, en images de flagcdn.com ; les sprites et les drapeaux sont chargés par le navigateur, pas par les services. Les talents, objets et attaques réellement joués viennent des équipes scrapées. La base sert de cache : un nom déjà enrichi n'est jamais redemandé. Les noms de Limitless sont convertis en identifiants PokéAPI (« Hisuian Arcanine » donne `arcanine-hisui`, « Indeedee ♀ » `indeedee-female`) ; un nom introuvable est affiché et réessayé au passage suivant, sans bloquer le reste. Les résultats partent par lots de 50 : si PokéAPI tombe en route, les lots déjà envoyés restent enregistrés.

### Saisie d'un tournoi local (étape 2)

Navigateur → gateway → `tournament-service` `POST /api/tournaments` avec le JWT. Le service vérifie le jeton, valide le niveau de détail (`winner` = 1 classement, `top16` = 2 à 16 classements contigus) et enregistre avec `source='local'`. Le format et chaque Pokémon doivent déjà exister en base (tournois scrapés), sinon 422 ; la saisie ne crée ni format ni Pokémon, et une équipe n'a pas de doublon. Le formulaire propose les formats connus et les Pokémon légaux du format.

### Créateur d'équipes (étape 3)

Le frontend charge `/api/formats/{code}/legal-pokemon`, l'utilisateur choisit jusqu'à 6 Pokémon, le frontend affiche les statistiques de `/api/stats/...` pour les Pokémon et paires choisis et les trois Pokémon à ajouter de `/api/suggestions`, puis `POST /api/teams` pour sauvegarder. La page Face-à-face appelle `/api/predict` avec deux équipes.

### Réentraînement du modèle

L'`entraineur`, réveillé par les événements Redis de l'import ([08-evenements.md](08-evenements.md)), lance l'entraînement de `app/train.py` : lecture des matchs dont les deux équipes sont connues, évaluation sur les tournois les plus récents, réentraînement sur tout, puis remplacement du modèle de chaque format dans une transaction.

## 5. Déploiement

### Développement local : Docker Compose

**[Reco]** `docker-compose.yml` à la racine lance MySQL, Redis, les deux API, le frontend et l'entraîneur (le scraper se lance à la demande), avec la configuration en variables d'environnement lues depuis `.env` (E-06, E-08). C'est l'environnement de travail quotidien.

### Kubernetes (minikube) : exigé par T-04 à T-10

Fichiers de `k8s/` (assemblés par `kustomization.yaml`) :

- `namespace.yaml` : namespace `pokemon`, Pod Security `restricted`
- `rbac.yaml` : ServiceAccounts, Role et RoleBinding `lecteur`
- `network-policies.yaml` : refus par défaut et listes blanches
- `mysql/` : `deployment.yaml`, `service.yaml`, `pvc.yaml`, `initdb/user-db.sh` (ConfigMap `mysql-initdb`)
- `tournament/` : `deployment.yaml`, `service.yaml`
- `redis/` : `deployment.yaml`, `service.yaml` ; `entraineur/` : `deployment.yaml`
- `user/` : `deployment.yaml`, `service.yaml`
- `frontend/` : `deployment.yaml`, `service.yaml`
- `scraper/` : `cronjob.yaml`
- `ingress.yaml` : gateway et `gateway-auth` (T-06)
- `hpa.yaml` : HorizontalPodAutoscaler du frontend, du `tournament-service` et du `user-service` (2 à 4 pods, 70 % CPU), lus par metrics-server (addon minikube activé par `demo.sh`, déjà présent sur GKE)
- `smoke-test.sh` : vérifications sur le cluster visé
- Secrets `app-secrets` et `pokemon-tls` : créés à la main, jamais dans le dépôt.


- Services Kubernetes en `ClusterIP` ; seul l'Ingress est exposé.
- Mots de passe MySQL, clé JWT et jeton interne dans le Secret `app-secrets`, jamais dans le dépôt.
- MySQL avec un **PersistentVolumeClaim** (T-08 « système de fichiers »).
- Sondes : `livenessProbe` sur `/health` (sans base) ; `readinessProbe` sur `/ready` (base jointe) pour `tournament-service` et `user-service`, sur `/health` pour le frontend ; `startupProbe` pendant les migrations.
- Images `belgacemmenad/pokemon-tournament`, `pokemon-user`, `pokemon-frontend` et `pokemon-scraper`, étiquette = version, sur Docker Hub (T-05, V-04).

### Sécurité (palier 18/20)

**[Reco]** dans cet ordre, du moins coûteux au plus coûteux : Secrets + RBAC minimal par ServiceAccount, conteneurs non-root (`USER` dans le Dockerfile), `NetworkPolicy` (MySQL n'est joignable que par le `tournament-service`, le `user-service` et l'`entraineur`, et Redis que par le `tournament-service` et l'`entraineur`), HTTPS sur l'Ingress. Le mTLS (service mesh) n'est pas fait : voir le rapport.

### Cloud (palier 20/20, bonus)

**[Reco]** GKE, cohérent avec les labs Google (LABS) ; création du cluster par Terraform (vu en cours). Lancé une fois le déploiement minikube stable.

Fait à l'étape 12 : `infra/gke/` (Terraform, fournisseur `hashicorp/google`) crée un cluster **zonal** `pokemon` de trois nœuds `e2-medium` en `europe-west1-b`, avec **Dataplane V2** pour appliquer les NetworkPolicy. Les manifestes `k8s/` sont les mêmes que sur minikube ; ingress-nginx est installé depuis son manifeste « cloud » (version figée), qui expose la gateway par un Service `LoadBalancer`. L'état Terraform reste local (projet d'un seul utilisateur, cluster détruit après les captures). Dernière version testée sur GKE : la 1.0.1 (1er décembre) ; l'autoscaling, Redis et l'entraîneur, ajoutés ensuite, sont vérifiés sur minikube et sur kind.

## 6. Structure du dépôt

Chemins principaux du dépôt :

- `README.md`, `demo.sh`, `docker-compose.yml`, `.env.example` (variables sans valeurs secrètes), `ruff.toml`
- `docs/` : ce dossier ; `docs/rapport/` : rapport, captures et `schemas/` (sources Graphviz et PNG)
- `services/tournament-service/` : `app/` (dont `tournament.proto`), `migrations/` (001 à 014), `tests/`, `Dockerfile`, `pyproject.toml`, `uv.lock`
- `services/user-service/` : `app/`, `migrations/`, `tests/`, `Dockerfile`, `pyproject.toml`, `uv.lock`
- `services/scraper/` : `scraper.py`, `tournament.proto`, `tests/` (avec `fixtures/`), `Dockerfile`, `pyproject.toml`, `uv.lock`
- `services/frontend/` : `app/` (avec `templates/` et `static/`), `tests/`, `Dockerfile`, `pyproject.toml`, `uv.lock`
- `k8s/` : manifestes Kubernetes (voir la section 5)
- `infra/gke/` : Terraform du cluster GKE
- `.github/` : `workflows/ci.yml`, `ISSUE_TEMPLATE/`, `pull_request_template.md`
