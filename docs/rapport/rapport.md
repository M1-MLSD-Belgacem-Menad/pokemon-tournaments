# Rapport : tournois Pokémon VGC en microservices

## 1. Résumé et liens

L'application recense les tournois Pokémon VGC (doubles, règlement en vigueur) récupérés chaque jour par un scraper, enrichit les Pokémon (types, statistiques, attaques, talents, objets, sprites), permet de saisir un tournoi local après connexion et propose un créateur d'équipe limité aux Pokémon légaux, avec winrates par matchup et par paire. Elle tourne en quatre services Python, plus un entraîneur relié par des événements Redis, sur Kubernetes (minikube ; déployée aussi sur GKE, créé par Terraform, jusqu'à la version 1.0.1).

| | |
|---|---|
| Membres | Menad Acheraiou, Belgacem Smaali (Master 1 MLSD, Programmation distribuée) |
| Dépôt GitHub | https://github.com/M1-MLSD-Belgacem-Menad/pokemon-tournaments |
| Version rendue | [`v1.1.1`](https://github.com/M1-MLSD-Belgacem-Menad/pokemon-tournaments/releases/tag/v1.1.1) : la 1.1.0 avec deux textes du site corrigés. La 1.1.0 ajoute Redis et l'entraîneur relié par des événements (palier 15). Elle a été testée le 25 décembre avec les images Docker Hub, sur Docker Compose et sur un minikube neuf (smoke test 38/38). Dernière version testée sur GKE : 1.0.1 (27/27). Ajouts précédents : autoscaling et `demo.sh` (1.0.3), nombre de tournois importés et `./demo.sh plus` (1.0.4) |
| Images Docker Hub | [`belgacemmenad/pokemon-tournament`](https://hub.docker.com/r/belgacemmenad/pokemon-tournament), [`pokemon-user`](https://hub.docker.com/r/belgacemmenad/pokemon-user), [`pokemon-frontend`](https://hub.docker.com/r/belgacemmenad/pokemon-frontend), [`pokemon-scraper`](https://hub.docker.com/r/belgacemmenad/pokemon-scraper), étiquette `1.1.1`. L'entraîneur réutilise l'image `pokemon-tournament`. S'y ajoutent deux images officielles : `mysql:8.4` et `redis:8.12-alpine` |
| Documentation | [README](https://github.com/M1-MLSD-Belgacem-Menad/pokemon-tournaments/blob/main/README.md), [architecture](https://github.com/M1-MLSD-Belgacem-Menad/pokemon-tournaments/blob/main/docs/02-architecture.md), [apprentissage](https://github.com/M1-MLSD-Belgacem-Menad/pokemon-tournaments/blob/main/docs/07-apprentissage.md), [événements Redis](https://github.com/M1-MLSD-Belgacem-Menad/pokemon-tournaments/blob/main/docs/08-evenements.md) |

Les paliers de la grille (10 à 20, plus le bonus gRPC) sont repris avec leur preuve dans le tableau de la section 11.

## 2. Architecture

![Schéma 1 : architecture logique et protocoles](schemas/1-architecture.png)

*Schéma 1 : architecture logique et protocoles*

| Composant | Rôle |
|---|---|
| `frontend` | Pages HTML rendues côté serveur (FastAPI et Jinja2). Il joue le rôle de BFF : il appelle les deux API en REST/JSON synchrone, par le nom DNS interne des Services (timeout de 10 s), sans logique métier. |
| `user-service` | Inscription, connexion, émission des JWT. Propriétaire du schéma `user_db`. |
| `tournament-service` | Tournois, Pokémon, statistiques, winrates, modèle de matchs, archétypes. REST sur le port 8000 et gRPC sur le port 50051. Propriétaire de `tournament_db`. |
| `scraper` | CronJob quotidien (6 h, heure de Paris) : lit l'API JSON de Limitless (`requests`), envoie les tournois par gRPC, puis enrichit les Pokémon avec PokéAPI. N'écrit jamais en base. |
| `entraineur` | Deployment à une réplique, même image que le `tournament-service`, autre commande (`python -m app.entraineur`) : attend les événements `TournoiImporte` dans Redis et recalcule le modèle de matchs et les archétypes, une fois par lot d'imports. |
| Redis 8.12 | Liste d'événements entre le `tournament-service` (émetteur) et l'entraîneur (récepteur). |
| MySQL 8.4 | Une instance, deux schémas, un compte par schéma. |

**Origine des données Pokémon.** Les talents, objets et attaques jouées viennent de Limitless (les équipes des joueurs). PokéAPI fournit les types, les statistiques de base, les sprites et le détail des attaques (type, catégorie, puissance).

**Choix justifiés**

- **gRPC pour l'import interne, REST pour le navigateur.** L'import d'un tournoi est un gros message structuré, envoyé par un seul client connu : un contrat Protocol Buffers (proto3) typé et un RPC unaire `Import` valent mieux qu'un JSON non vérifié. Le navigateur, lui, parle HTTP et JSON, donc REST. Les messages gRPC acceptés par le serveur vont jusqu'à 64 Mo (la limite par défaut de 4 Mo est trop basse pour un gros tournoi).
- **Une base par service, une seule instance MySQL.** Chaque service a son schéma (`tournament_db`, `user_db`) et un compte MySQL limité à ce schéma. Il n'existe aucune clé étrangère entre les deux bases : `created_by` et `user_id` sont des références logiques (migrations 008 et 009). Une seule instance économise la mémoire d'un minikube de 4 Go.
- **JWT sans état.** Le `user-service` signe un JWT HS256 (claims `sub`, `username`, `iat` et `exp`, validité de 24 h) ; le `tournament-service` le valide localement avec la clé partagée, sans appel réseau. Contrepartie : un JWT émis reste valable jusqu'à son expiration, il n'y a pas de révocation.
- **Ingress plutôt qu'un service mesh.** Un mesh (Istio, Linkerd) apporterait le mTLS entre services, mais ajoute un proxy par pod et un plan de contrôle, trop lourds pour la mémoire disponible. Le mTLS n'est donc pas fait. Son absence est compensée (sans chiffrement) par des NetworkPolicy en refus par défaut avec des listes blanches, et par un jeton interne sur les routes `/internal/*` et sur l'appel gRPC.

**Flux de bout en bout**

- **(a) Saisie d'un tournoi local.** Le navigateur envoie un formulaire en HTTPS à l'Ingress, qui le route vers le `frontend`. Le frontend lit le JWT dans le cookie et envoie `POST /api/tournaments` au `tournament-service` avec `Authorization: Bearer`. Le service valide le JWT localement, contrôle le format et les Pokémon (422 s'ils sont inconnus), puis écrit dans `tournament_db`.
- **(b) Import quotidien.** Le CronJob `scraper` interroge l'API Limitless en HTTPS, envoie chaque tournoi par gRPC (`TournamentImporter.Import`, métadonnée `x-internal-token`), et le `tournament-service` l'écrit en une transaction MySQL (idempotent grâce à `UNIQUE(source_url)`). Le scraper demande ensuite les noms à enrichir (`GET /internal/enrich/missing`), les cherche sur PokéAPI et les envoie par `POST /internal/enrich`, par lots de 50.

- **(c) Réentraînement par événements (palier 15, figure 16).**
  - **Événement** : après chaque nouveau tournoi scrapé écrit en base, le `tournament-service` ajoute à la liste Redis `evenements` (`LPUSH`) un événement JSON `TournoiImporte` : identifiant unique, type, version, date, et le tournoi (id, format, URL).
  - **Traitement par lot** : l'entraîneur déplace l'événement dans `evenements:en-cours` (`BLMOVE`, bloquant) et attend 30 secondes sans nouvel événement. Un passage du scraper (20 à 30 tournois, donc autant d'événements) donne ainsi un seul entraînement. Il vide ensuite `evenements:en-cours`.
  - **Pannes** : si l'entraîneur s'arrête pendant l'entraînement, le lot reste dans `evenements:en-cours`. Il le reprend au redémarrage, trois fois au plus : ensuite le lot est abandonné, pour qu'un entraînement qui plante toujours ne bloque pas la suite. Un événement reçu deux fois ne pose pas de problème : l'entraînement recalcule tout depuis la base. Si Redis est indisponible, l'import réussit quand même (le tournoi est en base, l'erreur est écrite dans les logs) ; le modèle sera recalculé au prochain événement.
  - **À la main** : `redis-cli LPUSH evenements manuel` relance l'entraînement (testé par le smoke test).

Le modèle de données est au schéma 4 (section 11). Les migrations SQL numérotées sont appliquées au démarrage de chaque service, avec une table `schema_version` et un verrou `GET_LOCK` pour que deux répliques ne migrent pas en même temps (`app/db.py`).

## 3. Déploiement Kubernetes

![Schéma 2 : déploiement Kubernetes](schemas/2-kubernetes.png)

*Schéma 2 : déploiement Kubernetes*

Tout est dans `k8s/`, assemblé par kustomize (`kubectl apply -k k8s/`). La section `images` de `kustomization.yaml` fixe le compte Docker Hub et la version ; un `configMapGenerator` fabrique la ConfigMap `mysql-initdb` (script de création de `user_db`).

- **Ingress** `networking.k8s.io/v1`, servi par le contrôleur ingress-nginx qui joue le rôle d'API gateway : routage L7 par préfixe (`/api/auth` vers le `user-service`, `/api` vers le `tournament-service`, `/` vers le frontend), terminaison TLS avec le Secret `pokemon-tls`, redirection du HTTP vers le HTTPS (308). `/internal/` n'a aucune règle : la requête tombe sur le frontend, qui répond 404. Un second Ingress, `gateway-auth`, limite `/api/auth/login` et `/login` (`pathType: Exact`) à 20 requêtes par minute et par adresse IP, avec une rafale tolérée de 20 (`limit-rpm`, `limit-burst-multiplier` à 1).
- **Deployments** : `frontend`, `user-service` et `tournament-service`, de 2 à 4 répliques selon la charge (voir l'autoscaling ci-dessous) ; Services de type ClusterIP (8000, plus 50051 pour le gRPC). Le `tournament-service` et le `user-service` attendent MySQL dans un initContainer `wait-mysql`.
- **Sondes** du `tournament-service` et du `user-service` : `startupProbe` (laisse le temps aux migrations), `readinessProbe` sur `/ready` (fait un `SELECT 1` sur la base) et `livenessProbe` sur `/health` (sans accès à la base). Le frontend, sans base, n'a que `/health`.
- **Redis et entraîneur** : un Deployment `redis` à 1 réplique en stratégie `Recreate` (image officielle `redis:8.12-alpine`, utilisateur 999, `appendonly` sur un volume `emptyDir` : les événements en attente survivent à un redémarrage du conteneur, pas à la suppression du pod) et un Deployment `entraineur` à 1 réplique, aussi en `Recreate`, pour qu'il n'y ait jamais deux entraînements en même temps.
- **MySQL** : un Deployment à 1 réplique en stratégie `Recreate` (le volume `ReadWriteOnce` ne se monte qu'une fois), avec le PVC `mysql-data` de 1 Gi.
- **Secrets** : `app-secrets` (mots de passe, `JWT_SECRET`, `INTERNAL_TOKEN`) est créé à la main depuis `.env`, jamais dans le dépôt, et lu par `secretKeyRef`. `pokemon-tls` contient le certificat auto-signé.
- **CronJob** `scraper` (0 6 * * *) : `timeZone: Europe/Paris`, `concurrencyPolicy: Forbid`, `backoffLimit: 0`. L'ancien CronJob `entrainement` de 7 h est remplacé par l'entraîneur : le modèle est recalculé juste après l'import, au lieu d'une heure fixe.
- **Ressources** : requêtes et limites de CPU et de mémoire sur chaque conteneur. Les limites de mémoire de MySQL, des deux API et du frontend sont calées sur des mesures faites sur minikube (commentaires des manifestes) ; celles du scraper, de Redis et de l'entraîneur sont estimées. Le scraper n'est pas un pod permanent : il n'occupe de la mémoire que pendant son exécution.
- **Autoscaling** (`k8s/hpa.yaml`) : un HorizontalPodAutoscaler `autoscaling/v2` par service sans état fait varier le nombre de pods de 2 à 4, avec une cible de 70 % des requests CPU (moyenne des pods), lue par metrics-server (addon de minikube, déjà présent sur GKE). Les Deployments n'ont pas de champ `replicas` : sinon chaque `kubectl apply` ramènerait le nombre de pods à cette valeur en pleine charge.
- **Test de charge** : sur minikube, le 2 décembre, images 1.0.4 (figure 2). Sous 4 min 30 de charge (24 clients en parallèle sur les pages du site), le `tournament-service` est monté à 4 pods en 1 min 30 environ (jusqu'à 258 % des requests CPU), le frontend et le `user-service` à 3. Tout redescend à 2 pods après la fenêtre de stabilisation par défaut de 5 minutes. Le `user-service` est monté alors que les pages chargées ne l'appellent pas : un relevé du début du test, avant ceux de la figure 2, le montre à 92 % de sa request, puis il retombe à 16 %. Nous n'avons pas identifié la cause de ce pic. Sa request n'est que de 50m : environ 46m par pod suffisent à dépasser la cible. Au pic, MySQL consomme 676m de CPU, sous sa limite de 1 CPU. Il n'a pas de HPA : une base à une seule réplique ne se duplique pas en ajoutant des pods.

![Figure 1 : pods, Services, PVC, Ingress et CronJobs sur minikube (images 1.0.1)](minikube-ressources.png)

*Figure 1 : pods, Services, PVC, Ingress et CronJobs sur minikube (images 1.0.1)*

![Figure 2 : HorizontalPodAutoscaler avant et pendant la charge, puis CPU des pods (minikube, images 1.0.4)](minikube-hpa-charge.png)

*Figure 2 : HorizontalPodAutoscaler avant et pendant la charge, puis CPU des pods (minikube, images 1.0.4)*

## 4. Sécurité (palier 18)

| Mesure | Détail et où le vérifier |
|---|---|
| RBAC | Un ServiceAccount par service (l'entraîneur partage celui du `tournament-service`), sans jeton monté ni droit sur l'API Kubernetes. Un compte `lecteur` (Role et RoleBinding en lecture seule : pods, logs, services, déploiements) illustre le moindre privilège. `k8s/rbac.yaml`, vérifié par `kubectl auth can-i` dans le smoke test. |
| NetworkPolicy | `default-deny-ingress`, puis listes blanches : MySQL (3306) depuis le `tournament-service`, le `user-service` et l'entraîneur ; Redis (6379) depuis le `tournament-service` et l'entraîneur seulement, ce qui remplace un mot de passe Redis ; le `tournament-service` depuis le frontend, le scraper et ingress-nginx (8000), et depuis le scraper seul sur 50051 ; le `user-service` depuis le frontend et ingress-nginx ; le frontend depuis ingress-nginx. Elles sont appliquées par le CNI : Calico sur minikube, Dataplane V2 (`ADVANCED_DATAPATH`) sur GKE, kindnet en CI. |
| Pod Security Admission | `enforce`, `warn` et `audit` au profil `restricted` (version v1.33) sur le namespace : un pod non conforme est refusé. |
| `securityContext` | `runAsNonRoot`, UID 65534 (MySQL et Redis : 999), profil seccomp `RuntimeDefault`, `readOnlyRootFilesystem`, capacités `drop: ALL`, `allowPrivilegeEscalation: false`. |
| HTTPS | TLS sur l'Ingress, HTTP redirigé (308), certificat auto-signé. |
| Authentification | Mots de passe hachés avec bcrypt ; à la connexion, un faux hash (`DUMMY_HASH`) est comparé quand le compte n'existe pas, pour ne pas révéler les noms d'utilisateurs par le temps de réponse. JWT HS256 ; cookie `HttpOnly`, `SameSite=Lax` et `Secure` derrière HTTPS, relayé par le frontend en `Authorization: Bearer`. |
| Jeton interne | Les routes `/internal/*` exigent l'en-tête `X-Internal-Token`, l'appel gRPC `Import` la métadonnée `x-internal-token` (réponse `UNAUTHENTICATED` sinon) ; comparaison à temps constant, en plus de l'Ingress et de la NetworkPolicy. Le canal gRPC lui-même n'est pas chiffré (`add_insecure_port`). |
| Limite de débit | Voir la section 3 (Ingress `gateway-auth`) : au-delà, réponse 503. |
| Trivy | Dans la CI, figé par empreinte `sha256` : manifestes rendus sans alerte HIGH ou CRITICAL, images sans faille HIGH ou CRITICAL qui a un correctif (bloquant au tag de version seulement, car l'image Python de base est parfois reconstruite plusieurs jours après le correctif Debian). |
| Registre Docker Hub | Double authentification et un seul jeton d'accès, `github-ci`, limité à « Repo Read & Write », qui expire le 1er mars 2027. |
| CI | `permissions: contents: read` ; les actions tierces du job `publish` (QEMU, Buildx, login Docker Hub), qui manipulent le jeton Docker Hub, sont figées par SHA de commit. |

![Figure 3 : double authentification activée sur Docker Hub](docker_2fa.png)

*Figure 3 : double authentification activée sur Docker Hub*

![Figure 4 : jeton d'accès Docker Hub limité à Repo Read & Write, avec date d'expiration](docker_jetons.png)

*Figure 4 : jeton d'accès Docker Hub limité à Repo Read & Write, avec date d'expiration*

Le smoke test `k8s/smoke-test.sh` rejoue ces vérifications en une commande (38 sur 38 sur un minikube neuf avec les images 1.1.0 de Docker Hub, Redis et entraîneur compris ; 30 sur 30 en 1.0.4, avant Redis ; 27 sur 27 en 1.0.1, avant l'autoscaling) : page en HTTPS, redirection 308, `/internal/import` en 404, limite de débit, flux autorisés et bloqués entre pods, droits des comptes de service, utilisateur non-root, pod non conforme refusé, et un événement écrit avec `redis-cli` qui doit apparaître dans les logs de l'entraîneur.

![Figure 5 : smoke test sur minikube, 38 vérifications sur 38 (images 1.1.0, 25 décembre)](minikube-smoke-test.png)

*Figure 5 : smoke test sur minikube, 38 vérifications sur 38 (images 1.1.0, 25 décembre)*

Chaque ligne du smoke test commence par « ok » quand le résultat attendu est obtenu : ouvert pour un flux autorisé, bloqué pour un flux interdit (frontend vers MySQL et vers le port gRPC 50051, par exemple), refusé pour une lecture de secret par un compte de service.

Les figures 1 et 7 datent de la version 1.0.1, la figure 8 de la 0.8.0. Depuis, trois éléments ont changé : l'Ingress `gateway-auth` (1.0.0, absent de la figure 8), les HorizontalPodAutoscaler (1.0.3, figures 2 et 5), puis Redis et l'entraîneur (1.1.0, figures 5 et 16), qui remplacent le CronJob `entrainement` visible sur les figures 1 et 8.

## 5. CI/CD et qualité

![Schéma 3 : pipeline GitHub Actions](schemas/3-ci-cd.png)

*Schéma 3 : pipeline GitHub Actions*

- **lint** : ruff (contrôle et format), `kubectl kustomize`, Trivy sur les manifestes rendus, `terraform fmt` et `validate`.
- **test** : matrice sur les quatre services, avec des service containers MySQL 8.4 et Redis jetables. **234 tests** (118 `tournament-service`, dont 7 sur les événements, 23 `user-service`, 39 scraper, 54 frontend), comptés sur la version `v1.1.1`. Le scraper n'appelle jamais les vrais sites en test : il lit des réponses enregistrées de Limitless et de PokéAPI. Chaque job construit aussi l'image et la scanne avec Trivy.
- **deploy** : un cluster kind jetable reçoit `k8s/` et le contrôleur ingress-nginx, puis `k8s/smoke-test.sh` vérifie le tout.
- **publish**, au tag `v*` seulement et avec `needs: [lint, test, deploy]` : `buildx` et QEMU construisent des images multi-architecture `amd64` et `arm64`, publiées sur Docker Hub.
- **Dockerfiles** : `python:3.12-slim`, `uv sync --frozen` (installation reproductible d'après `uv.lock`), `USER nobody`.
- **Compose** (développement) : `healthcheck` sur MySQL, Redis, les deux API et le frontend, `depends_on` avec `condition: service_healthy`, ports publiés sur `127.0.0.1` seulement, profil `scraper` pour la tâche ponctuelle ; Redis et l'entraîneur démarrent avec le reste.
- **Scraper** : une pause entre requêtes, un `User-Agent` explicite, et une nouvelle tentative après un 429 en respectant l'en-tête `Retry-After`.
- Une branche et une PR par tâche, CI verte avant fusion.

![Figure 6 : étiquettes des quatre dépôts Docker Hub, de 1.0.0 à 1.1.0 (réponse de l'API Docker Hub, 25 décembre)](dockerhub-tags.png)

*Figure 6 : étiquettes des quatre dépôts Docker Hub, de 1.0.0 à 1.1.0 (réponse de l'API Docker Hub, 25 décembre)*

## 6. Cloud : GKE avec Terraform

`infra/gke/` crée avec Terraform (IaC) un `google_container_cluster` zonal (projet `pokemon-tournaments`, zone `europe-west1-b`) et un `node_pool` de 3 nœuds `e2-medium`. Avec 2 nœuds, les pods système laissent trop peu de CPU et des pods restent en `Pending`. Les manifestes sont les mêmes que sur minikube ; ingress-nginx est installé depuis son manifeste « cloud » (version figée `controller-v1.15.1`), qui crée un Service `LoadBalancer`.

Le 18 novembre, la version 0.8.0 a été déployée (smoke test 19/19 à l'époque) ; le 1er décembre, la version 1.0.1 a passé le smoke test 27/27 sur GKE. Les versions suivantes (autoscaling, puis Redis et l'entraîneur) n'ont pas été redéployées sur GKE ; elles sont vérifiées sur minikube et sur kind dans la CI. Le cluster est détruit après chaque série de captures (`terraform destroy`) : il coûte environ 0,15 $ de l'heure. Tant qu'il tourne, l'application est joignable par son adresse publique ; l'équilibreur est limité à notre adresse IP (`loadBalancerSourceRanges`, section GKE du README).

Les trois captures suivantes sont la preuve du palier 20. La figure 7 montre la sortie du smoke test du 1er décembre sur le cluster GKE (contexte `gke_…`, images 1.0.1) : 27 vérifications sur 27. Les deux premières lignes affichées par le script, « Attente des déploiements... » et « Gateway », manquent sur cette capture ; les 27 vérifications y sont toutes. La figure 8 (18 novembre, version 0.8.0) montre les trois nœuds, l'adresse publique de l'équilibreur, les pods, Services, Ingress et CronJobs du namespace `pokemon`, puis un `curl` sur cette adresse qui répond 200. Les captures de pages GKE ont été prises par `kubectl port-forward`, car l'antivirus de la machine de capture bloque le certificat auto-signé ; seul ce `curl` prouve donc l'accès public. La figure 9 est la page d'accueil de ce même cluster : les 26 tournois y ont été importés par un Job lancé depuis le CronJob du scraper, dans la base MySQL du cluster.

![Figure 7 : smoke test 27/27 sur le cluster GKE, version 1.0.1 (1er décembre)](gke-smoke-test.png)

*Figure 7 : smoke test 27/27 sur le cluster GKE, version 1.0.1 (1er décembre)*

![Figure 8 : cluster GKE (18 novembre) : nœuds, adresse publique, pods et réponse 200](gke-cluster.png)

*Figure 8 : cluster GKE (18 novembre) : nœuds, adresse publique, pods et réponse 200*

![Figure 9 : page d'accueil servie par le cluster GKE (18 novembre) : 26 tournois importés par un Job lancé depuis le CronJob du scraper](gke-liste.png)

*Figure 9 : page d'accueil servie par le cluster GKE (18 novembre) : 26 tournois importés par un Job lancé depuis le CronJob du scraper*

## 7. Lancer l'application et ce qu'on doit voir

Toutes les commandes sont dans le [README](https://github.com/M1-MLSD-Belgacem-Menad/pokemon-tournaments/blob/main/README.md). Le plus rapide : `./demo.sh compose` (ou `./demo.sh minikube`) fait tout en une commande, de la création de `.env` à l'entraînement du modèle (le script attend que l'entraîneur ait fini), avec les images Docker Hub (section « Démarrage rapide » du README). Il demande à Limitless les 20 derniers tournois VGC avec Compose, 30 sur minikube (valeur du CronJob), et garde ceux commencés depuis plus de 24 heures : un tournoi en cours n'est pas complet, il est repris par un import suivant. On en obtient donc souvent moins (12 avec Compose et 22 sur minikube lors d'un test du 23 décembre ; 20 et 30, donc tous, le 25 décembre). `./demo.sh plus` en ajoute (les 50 derniers par défaut, avec le même filtre) et réentraîne le modèle. Étape par étape :

1. **Configuration** : copier `.env.example` en `.env` et le remplir. Les mots de passe ne contiennent que des lettres et des chiffres ; `JWT_SECRET` et `INTERNAL_TOKEN` (deux valeurs différentes) font au moins 32 caractères, sinon le `tournament-service` refuse de démarrer.
2. **Docker Compose** : `docker compose up --build`, puis http://localhost:8080. Les pages sont vides tant que rien n'est importé : lancer `docker compose run --rm --build scraper` (20 derniers tournois, moins ceux de moins de 24 heures ; `SCRAPE_LIMIT` dans `.env` pour en changer le nombre).
3. **Entraînement** : rien à lancer, l'entraîneur recalcule le modèle environ 30 secondes après le dernier tournoi importé (`docker compose logs -f entraineur` pour le suivre ; `docker compose exec redis redis-cli LPUSH evenements manuel` pour le relancer à la main). Le modèle demande au moins 3 tournois et 200 matchs du format, les archétypes au moins 500 équipes. En dessous, le Face-à-face et le créateur d'équipe le disent et proposent `./demo.sh plus` ; les winrates portent le badge « peu de données » sous 30 matchs.
4. **minikube** : `minikube start --cni=calico`, addons `ingress` et `metrics-server`, attente du contrôleur ingress-nginx, Secrets créés depuis `.env`, certificat auto-signé, `kubectl apply -k k8s/`. Ajouter `127.0.0.1 pokemon.local` au fichier hosts et lancer `minikube tunnel` (pilote Docker), puis https://pokemon.local (accepter le certificat). Le scraper se lance à la main par `kubectl -n pokemon create job --from=cronjob/scraper scraper-manuel` ; l'entraîneur suit tout seul (`kubectl -n pokemon logs -f deploy/entraineur`).
5. **Vérification** : `bash k8s/smoke-test.sh`, qui n'a besoin ni du fichier hosts ni du tunnel.
6. **GKE** : `terraform apply` dans `infra/gke`, ingress-nginx, puis les mêmes commandes que minikube.

## 8. Captures des fonctionnalités

Pages vues dans le thème sombre (le thème suit celui du système, un bouton permet de le changer). Prises le 1er décembre sur des minikube alimentés par le scraper : le créateur, la fiche et le Face-à-face viennent d'un cluster à 105 tournois M-C, la liste et la saisie d'un cluster à 9 tournois, le détail d'un tournoi du cluster de vérification (5 tournois). Elles sont antérieures à la 1.1.0 : la mention « recalculées chaque nuit » de la figure 14 n'est plus valable, les archétypes sont recalculés après chaque import.

![Figure 10 : liste des tournois](app-liste.png)

*Figure 10 : liste des tournois*

**Liste des tournois** : nombre de tournois, de participations et de formats, puis les tournois du plus récent au plus ancien.

![Figure 11 : détail d'un tournoi avec son top 16](app-tournoi.png)

*Figure 11 : détail d'un tournoi avec son top 16*

**Détail d'un tournoi** : podium avec les équipes complètes, puis le top 16 avec drapeaux, bilans et sprites ; un clic sur un joueur ouvre le détail de son équipe (talent, types, attaques).

![Figure 12 : fiche d'un Pokémon avec l'intervalle de confiance du winrate](ml-fiche-fiabilite.png)

*Figure 12 : fiche d'un Pokémon avec l'intervalle de confiance du winrate*

**Fiche d'un Pokémon** : usage dans le format, winrate avec son intervalle de confiance, attaques, objets, talents et coéquipiers les plus joués.

![Figure 13 : saisie d'un tournoi local](app-saisie.png)

*Figure 13 : saisie d'un tournoi local*

**Saisie d'un tournoi local** : après connexion, « vainqueur seul » ou classement jusqu'au top 16 ; le format se choisit dans une liste et les champs Pokémon proposent les Pokémon connus.

![Figure 14 : créateur d'équipe : suggestions, archétype, équipes proches](ml-createur-suggestions.png)

*Figure 14 : créateur d'équipe : suggestions, archétype, équipes proches*

**Créateur d'équipe** : avec Incineroar et Rillaboom choisis, le site propose trois Pokémon à ajouter (avec la raison de chaque proposition), l'archétype de l'équipe et les équipes de tournoi les plus proches.

![Figure 15 : Face-à-face à niveau égal, avec l'avertissement](ml-face-a-face.png)

*Figure 15 : Face-à-face à niveau égal, avec l'avertissement*

**Face-à-face** : probabilité de victoire à niveau de joueur égal, avec un avertissement quand l'effet des équipes n'est pas mesurable sur les données du cluster (section 10).

![Figure 16 : événements Redis sur minikube (25 décembre, images construites en local depuis le code de la 1.1.0)](evenements-redis.png)

*Figure 16 : événements Redis sur minikube (25 décembre, images construites en local depuis le code de la 1.1.0)*

**Événements Redis** : les 30 tournois du scraper donnent 30 événements et un seul entraînement. Redis arrêté, l'import répond toujours 201 et le `tournament-service` écrit l'erreur dans ses logs. Redis relancé, les 5 imports suivants donnent à nouveau un seul entraînement.

## 9. Choix et limites

- **Source des tournois** : l'API JSON publique de Limitless, plus stable que du HTML. Tous les joueurs et tous les matchs sont enregistrés, le top 16 seul est affiché : sinon les winrates ne viendraient que de joueurs qui ont gagné.
- **Pokémon légaux** : ceux joués dans les tournois scrapés du format courant. C'est plus simple que de recopier le règlement. La saisie locale est validée dans le même esprit : un tournoi local ne peut pas introduire un format ou un Pokémon jamais vu dans les tournois scrapés.
- **Format des tournois** : le format vient de Limitless, tel que l'organisateur l'a déclaré. Depuis le passage au règlement M-D début décembre, la plupart des tournois y sont déclarés « CUSTOM » (43 des 60 derniers le 25 décembre, contre 8 M-D, 8 M-C et 1 M-B). Ce format mélange des tournois M-D (une quinzaine des 43 portent « M-D » dans leur nom) et des tournois à règles spéciales (monotype par exemple). L'application propose par défaut le format du dernier tournoi importé en date et, le même jour, le premier par ordre alphabétique : c'est donc souvent « CUSTOM », parfois M-C ou M-D, et un autre format se choisit dans la liste. En « CUSTOM », les Pokémon légaux sont ceux joués dans ces tournois, pas ceux d'un règlement précis.
- **Frontend** : FastAPI et Jinja2, sans framework JavaScript : le site n'a besoin que de pages rendues côté serveur, un framework ajouterait une chaîne de build pour peu de gain.
- **Appels synchrones pour les pages, événements pour l'entraînement** : si le `tournament-service` est lent, le frontend attend (timeout de 10 s) ; seul l'entraînement, long et sans réponse attendue par un utilisateur, passe par Redis. Une liste Redis suffit pour un seul consommateur ; avec plusieurs services intéressés par le même événement, il faudrait un Stream Redis avec groupes de consommateurs, ou RabbitMQ. Redis n'a qu'une réplique et un volume `emptyDir` : un événement perdu retarde seulement le réentraînement jusqu'au prochain import. L'entraîneur partage la base du `tournament-service` (même image, même compte) : c'est un processus de travail du même domaine plutôt qu'un service avec ses propres données.
- **MySQL est un point de défaillance unique** : une seule réplique, un seul volume. Une vraie mise en production demanderait de la réplication.
- **Autoscaling sur le CPU seulement**, entre 2 et 4 pods ; la CI (cluster kind sans metrics-server) vérifie que les HPA existent, pas la montée en charge, testée à la main sur minikube. **Observabilité minimale** : les sondes et `kubectl logs`, sans métriques ni traces. L'entraîneur n'a pas de sonde : Kubernetes le relance s'il s'arrête, pas s'il se bloque.
- **Secrets** : stockés en base64 dans Kubernetes, sans chiffrement par un KMS. **gRPC non chiffré** : le trafic interne est en clair, protégé par la NetworkPolicy et le jeton interne (pas de mTLS, voir la section 2). **JWT** non révocables avant 24 h.
- **ingress-nginx** : le projet a arrêté sa maintenance en 2026, alors que c'est le seul composant exposé ; une implémentation de Gateway API serait la suite logique.
- **Qualité des données** : les listes d'équipes sont saisies par les joueurs sur Limitless, avec des fautes de frappe (« fakeout », « Flash Canoon »). Les noms que PokéAPI ne connaît pas restent affichés tels quels, sans type ni détails, et les statistiques les comptent à part de la bonne orthographe.
- **Images externes** : sprites (dépôt GitHub de PokéAPI) et drapeaux (flagcdn.com) sont chargés par le navigateur ; une URL de sprite qui ne vient pas de PokéAPI est refusée.

## 10. Apprentissage

Méthode complète, formules et mesures : [docs/07-apprentissage.md](https://github.com/M1-MLSD-Belgacem-Menad/pokemon-tournaments/blob/main/docs/07-apprentissage.md). L'objectif est de conseiller le joueur pendant qu'il construit son équipe ; la prédiction des matchs ne sert qu'à retirer le biais du niveau des joueurs.

- **Winrates fiables** : intervalle de Wilson à 95 %, winrate lissé par un prior Beta(5, 5), badge « peu de données » sous 30 matchs. Les winrates sont calculés en SQL par le `tournament-service`.
- **Suggestions** : avec un seul Pokémon choisi, classement par co-occurrence dans les équipes du format. Dès deux Pokémon, les 25 équipes de tournoi les plus proches (similarité de Jaccard au carré) votent pour leurs autres Pokémon. Mesure en cachant un Pokémon et en regardant s'il est dans les trois suggestions (hit@3, 18 tournois de test) : avec 5 Pokémon déjà choisis, la co-occurrence le retrouve dans 53 % des cas (29 % avec un seul Pokémon) et les voisins dans 69,5 % ; la première version, fondée sur le winrate des paires, n'atteint que 16 %.
- **Archétypes** : 12 familles d'équipes par k-means sphérique, recalculées par l'entraîneur après chaque import.
- **Modèle de matchs** : niveau des joueurs (Elo) en décalage fixe, puis un poids par Pokémon (régression logistique L2, NumPy et SciPy).

| Modèle (92 tournois M-C du 10 novembre, 1 087 matchs de test) | log-loss | précision |
|---|---|---|
| pile ou face | 0,693 | 50 % |
| niveau seul (Elo) | **0,682** | 54,6 % |
| niveau + Pokémon | 0,686 | 52,9 % |

À niveau égal, l'effet des équipes est de +0,004 de log-loss, intervalle à 95 % [−0,002 ; +0,009] : **la composition n'apporte pas de gain mesurable** sur ces données, et l'application l'indique par un avertissement. Ce verdict est recalculé à chaque entraînement : l'avertissement disparaît quand l'intervalle de l'écart est entièrement négatif, mesuré sur au moins 2 tournois de test. Avec peu de tournois, ce verdict est fragile : lors d'un essai du 25 décembre avec 19 tournois, l'avertissement disparaissait en M-D alors que le modèle ne faisait pas mieux que pile ou face (log-loss 0,6934 contre 0,6931). Les chiffres de la capture Face-à-face (1 615 matchs de test, log-loss 0,667 avec les équipes et 0,664 avec le niveau seul) diffèrent de ce tableau parce que les données diffèrent : le cluster de la capture contient 105 tournois du 1er décembre, le tableau vient de 92 tournois téléchargés le 10 novembre. La conclusion est la même (écart non significatif). Limites : les suggestions suivent la méta plutôt que ce qui gagne ; les données viennent d'un seul site, sur un mois.

## 11. Paliers du sujet et preuves

| Palier | Exigence | Ce qui est fait | Preuve |
|---|---|---|---|
| 10 | Un service, un Dockerfile, une image Docker Hub, un Deployment et un Service | Quatre services avec Dockerfile, images publiées par la CI, Deployment et Service par service (CronJob pour le scraper) | figures 1 et 6, `services/*/Dockerfile` |
| 12 | Une gateway | Ingress ingress-nginx : routage `/api/auth`, `/api`, `/`, TLS, `/internal/` fermé | figure 1 (Ingress), figure 5 (HTTPS, 308, 404), `k8s/ingress.yaml` |
| 14 | Un deuxième service relié | Frontend vers les deux API, scraper vers `tournament-service`, JWT du `user-service` validé par le `tournament-service` | schéma 1, figure 11 (données importées), `services/frontend/app/main.py` |
| 15 | Un troisième service relié par une liste d'événements | Redis 8.12 ; le `tournament-service` publie `TournoiImporte` (`LPUSH`), l'entraîneur le consomme (`BLMOVE`, liste `evenements:en-cours` pour reprendre un lot interrompu) et réentraîne une fois par lot ; import réussi même sans Redis | schémas 1 et 2, flux (c) de la section 2, `services/tournament-service/app/events.py` et `app/entraineur.py`, `tests/test_events.py`, figure 16 (30 tournois importés, un entraînement ; panne de Redis), figure 5 (accès à Redis) |
| 16 | Une base de données | MySQL 8.4, PVC `mysql-data`, un schéma et un compte par service, migrations numérotées | figure 1 (PVC `Bound`), schéma 4 (ci-dessous), `services/*/migrations/` |
| 18 | Sécurité | RBAC, NetworkPolicy, HTTPS, Pod Security `restricted`, non-root, Trivy, jeton interne, limite de débit, Docker Hub sécurisé ; mTLS non fait (section 2) | figures 3, 4 et 5, `k8s/rbac.yaml`, `k8s/network-policies.yaml` |
| 20 | Cloud | GKE créé par Terraform, mêmes manifestes, smoke test 27/27 sur la version 1.0.1 | figures 7, 8 et 9, `infra/gke/` |
| Bonus | gRPC | `TournamentImporter.Import` du scraper vers le `tournament-service`, contrat proto3 | figure 8 (Job du scraper terminé), figure 5 (port 50051 fermé au frontend), `tests/test_grpc.py` des deux services |

Modèle de données (schéma 4) : tables de `tournament_db` et `user_db`, clés étrangères en trait plein, références logiques sans clé étrangère en pointillé rouge, clés étrangères vers les tables de référence (regroupées) en pointillé gris.

![Schéma 4 : modèle de données](schemas/4-donnees.png)

*Schéma 4 : modèle de données*

## 12. Labs Google

Captures individuelles du profil de chaque membre (colonne MLSD) et rapports sur les deux derniers labs : joints au PDF.
