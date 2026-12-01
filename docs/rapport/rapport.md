# Rapport : tournois Pokémon VGC en microservices

| | |
|---|---|
| Binôme | Menad Acheraiou, Belgacem Smaali |
| Formation | Master 1 MLSD, Programmation distribuée |
| Dépôt GitHub | https://github.com/M1-MLSD-Belgacem-Menad/pokemon-tournaments |
| Images Docker Hub | `belgacemmenad/pokemon-tournament`, `pokemon-user`, `pokemon-frontend`, `pokemon-scraper` (étiquette `1.0.1`, publiées par la CI au tag Git `v1.0.1`) |
| Version rendue | `v1.0.1` (v1.0.0 et un correctif du scraper) |

## 1. Ce que fait l'application

1. **Tournois réels** : un scraper récupère chaque jour les tournois VGC (doubles, règlement en vigueur) de play.limitlesstcg.com. Il enregistre tous les joueurs, leurs équipes et tous les matchs. Le site affiche le top 16 avec les équipes complètes : objets, talents, attaques, types, statistiques et sprites. Les drapeaux des joueurs sont affichés à côté de leur nom.
2. **Espace utilisateur** : inscription, connexion (jeton JWT dans un cookie `HttpOnly`), saisie d'un tournoi local au niveau « vainqueur seul » ou « top 16 ».
3. **Créateur d'équipes** : seuls les Pokémon joués dans le format courant sont proposés. Pour chaque Pokémon et chaque paire, le site affiche le winrate calculé sur tous les matchs enregistrés, avec les matchups les plus fréquents. L'utilisateur peut enregistrer son équipe. Chaque winrate est affiché avec son intervalle de confiance et un badge « peu de données » quand il repose sur moins de 30 matchs. Le créateur propose les trois Pokémon les plus souvent associés à ceux déjà choisis, avec la raison de chaque proposition.
4. **Prédiction de matchs** : un modèle de régression logistique, réentraîné chaque jour à 7 h par un CronJob, mesure ce que la composition apporte à niveau de joueur égal (page Face-à-face). Il est évalué sur les tournois les plus récents, contre une prédiction à 50 % et contre le niveau des joueurs seul.

## 2. Paliers du sujet

La grille du sujet monte par paliers de 10 à 20. Le tableau dit, pour chacun, ce qui est fait et où le voir.

| Palier | Exigence | Ce qui est fait | Où le voir |
|---|---|---|---|
| 10 | Un service, un Dockerfile, une image sur Docker Hub, un Deployment et un Service Kubernetes | Quatre services Python (`tournament-service`, `user-service`, `frontend`, `scraper`), chacun avec son Dockerfile ; la CI publie les images sur Docker Hub au push d'un tag `v*` ; un Deployment et un Service par service (le scraper est un CronJob) | `services/*/Dockerfile`, `.github/workflows/ci.yml`, `k8s/`, capture `gke-cluster.png` |
| 12 | Une gateway | Ingress nginx : `/api/auth` vers le `user-service`, `/api` vers le `tournament-service`, le reste vers le frontend ; `/internal/` n'est jamais exposé | `k8s/ingress.yaml`, capture `gke-cluster.png` (Ingress et adresse publique) |
| 14 | Un deuxième service relié | Le frontend appelle les deux API ; le scraper envoie les tournois au `tournament-service` par gRPC ; le `tournament-service` vérifie les jetons émis par le `user-service` | `services/frontend/app/main.py`, `services/tournament-service/app/tournament.proto` |
| 16 | Une base de données | MySQL 8.4 avec volume persistant, un schéma et un compte par service, migrations SQL numérotées | `k8s/mysql/`, `services/*/migrations/` |
| 18 | Sécurité | RBAC, NetworkPolicy, HTTPS, Pod Security `restricted`, conteneurs non-root, Trivy, jeton interne, limite de débit, registre Docker Hub sécurisé, permissions minimales de la CI (détail plus bas) ; mTLS non fait (justifié plus bas) | `k8s/rbac.yaml`, `k8s/network-policies.yaml`, `k8s/smoke-test.sh`, captures `docker_2fa.png` et `docker_jetons.png` |
| 20 | Cloud | Cluster GKE créé par Terraform, mêmes manifestes que minikube, smoke test 19/19 vert le 18 novembre (version 0.8.0) ; le script actuel fait 27 vérifications | `infra/gke/`, section « Déploiement sur GKE » plus bas, captures `gke-*.png` |
| Bonus | gRPC | Appel `TournamentImporter.Import` du scraper vers le `tournament-service`, contrat typé dans un fichier `.proto` | `services/tournament-service/app/grpc_server.py` |

### Palier 18 : ce qui est en place

| Mesure | Détail | Où le vérifier |
|---|---|---|
| RBAC | Un ServiceAccount par service, sans droit sur l'API Kubernetes et sans jeton monté. Un compte `lecteur` avec un Role en lecture seule (pods, logs, services, déploiements ; pas les secrets) montre le moindre privilège | `k8s/rbac.yaml` ; le smoke test vérifie par `kubectl auth can-i` que `lecteur` peut lister les pods et lire les logs, mais ni supprimer des pods ni lire les secrets |
| NetworkPolicy | Tout trafic entrant refusé par défaut ; MySQL joignable seulement par le `tournament-service`, le `user-service` et le Job `entrainement` ; le port gRPC seulement par le scraper | `k8s/network-policies.yaml`, smoke test |
| HTTPS | Ingress en TLS, le HTTP est redirigé (308). Le certificat est auto-signé | smoke test |
| Pod Security | Profil `restricted` sur le namespace : pas de root, pas d'élévation de privilèges, profil seccomp obligatoire | `k8s/namespace.yaml` |
| Conteneurs | Utilisateur `nobody` (MySQL : `mysql`), système de fichiers en lecture seule, requêtes et limites de CPU et de mémoire | manifestes `k8s/`, smoke test |
| Trivy | Dans la CI : manifestes rendus sans alerte HIGH ou CRITICAL ; images sans faille HIGH ou CRITICAL qui a un correctif (bloquant au tag de version) | `.github/workflows/ci.yml` |
| Jeton interne | Les routes `/internal/*` du `tournament-service` exigent l'en-tête `X-Internal-Token` (variable `INTERNAL_TOKEN`, dans un Secret), en plus de l'Ingress qui ne les expose pas. L'appel gRPC `Import` exige le même jeton, en métadonnée `x-internal-token` (réponse `UNAUTHENTICATED` sinon), en plus de la NetworkPolicy | `services/tournament-service/app/auth.py`, tests |
| Limite de débit | `/api/auth/login` et la page `/login` du frontend (dont le formulaire appelle le même service) partagent une limite de 20 requêtes par minute et par adresse IP, avec une rafale de 20 de plus ; ensuite l'Ingress répond 503 | `k8s/ingress.yaml` (Ingress `gateway-auth`), smoke test (rafale sur les deux chemins, au moins une réponse refusée sur chacun) |
| Registre Docker Hub | Double authentification (2FA) activée sur le compte, et un seul jeton d'accès, `github-ci`, limité à « Repo Read & Write », qui expire le 1er mars 2027. La valeur du jeton n'est pas affichée | captures `docker_2fa.png` et `docker_jetons.png` |
| CI | `permissions: contents: read` : le jeton GitHub de la CI ne peut que lire le dépôt. L'envoi sur Docker Hub utilise ses propres secrets | `.github/workflows/ci.yml` |

![Double authentification activée sur Docker Hub](docker_2fa.png)

![Jeton d'accès Docker Hub limité à Repo Read & Write, avec date d'expiration](docker_jetons.png)

**mTLS non fait.** Le sujet demande RBAC et au moins une autre mesure ; nous en avons plusieurs (HTTPS, outil de contrôle, registre sécurisé). Le chiffrement mutuel entre services demande un service mesh comme Istio ou Linkerd. Chacun ajoute un proxy à chaque pod et un plan de contrôle, ce qui pèse sur la mémoire d'un minikube de 4 Go (sur une machine de 8 Go) déjà occupé par MySQL, les quatre services et le contrôleur Ingress. Nous l'avons remplacé par des NetworkPolicy en refus par défaut (seuls les chemins utiles sont ouverts) et par le jeton interne. Le trafic interne, y compris gRPC, reste donc en clair dans le cluster.

## 3. Architecture

```
                         Navigateur
                             │ HTTPS
                 ┌───────────▼────────────┐
                 │  Ingress nginx (TLS)   │
                 └──┬──────────┬───────┬──┘
           /        │  /api/   │       │ /api/auth/
   ┌───────▼──────┐ │          │ ┌─────▼────────┐
   │   frontend   │─┼──────────┼►│ user-service │ comptes, JWT
   │ (Jinja2)     │ │          │ └─────┬────────┘
   └──────┬───────┘ │          │       │ SQL (user_db)
          │  ┌──────▼──────────▼──┐    │
          └─►│ tournament-service │    │
             │ REST + gRPC        │    │
             └──▲───────────┬─────┘    │
     gRPC Import│           │ SQL      │
   ┌────────────┴┐   ┌──────▼──────────▼───┐
   │ scraper     │   │ MySQL               │
   │ (CronJob)   │   │ tournament_db       │
   └─────────────┘   │ user_db             │
   ┌─────────────┐   │                     │
   │ entrainement│──►│                     │
   │ (CronJob)   │   └─────────────────────┘
   └─────────────┘
```

- **Un service, une base** : chaque service a son schéma et un compte MySQL limité à celui-ci. Le scraper n'écrit jamais en base, il passe par le `tournament-service`.
- **Entraînement hors du service web** : le CronJob `entrainement` (7 h) calcule le modèle de matchs et les archétypes, et les écrit dans `tournament_db`.
- **Scraping hors du service web** : CronJob quotidien (6 h, heure de Paris). L'import est idempotent (même tournoi = rien n'est écrit) et se fait en une transaction.
- **Enrichissement** : types, statistiques de base, sprites et détails des attaques viennent de PokéAPI. La base sert de cache : un nom déjà enrichi n'est plus redemandé.
- **Frontend sans logique métier** : il affiche ce que renvoient les API ; les winrates sont calculés en SQL par le `tournament-service`.

Le détail (API, schéma de base, choix) est dans [`docs/02-architecture.md`](../02-architecture.md).

## 4. Lancer le projet

Le [README](../../README.md) donne toutes les commandes. En résumé :

| Environnement | Commandes |
|---|---|
| Docker Compose | `.env` à partir de `.env.example`, puis `docker compose up --build -d` et `docker compose run --rm --build scraper`, puis http://localhost:8080 |
| minikube | `minikube start --cni=calico`, addon ingress, secrets depuis `.env`, certificat auto-signé, `kubectl apply -k k8s/`, puis https://pokemon.local |
| GKE | `terraform apply` dans `infra/gke`, ingress-nginx, puis les mêmes commandes que minikube |

## 5. Captures d'écran

Les pages ci-dessous viennent de la version rendue, vues dans le thème sombre (le thème suit celui du système, un bouton permet de le changer). Elles ont été prises le 1er décembre sur un minikube alimenté par le scraper (9 tournois, 283 participations).

### Liste des tournois

La page affiche le nombre de tournois, de participations et de formats, puis la liste du plus récent au plus ancien.

![Liste des tournois](app-liste.png)

### Détail d'un tournoi : top 16, équipes, sprites et drapeaux

Le podium montre l'équipe complète des trois premiers (objets compris) ; chaque ligne suivante montre le joueur, son pays, son bilan et les sprites de son équipe, et un clic ouvre le détail : talent, types et attaques d'après PokéAPI.

![Détail d'un tournoi](app-tournoi.png)

![Tournoi sur GKE](gke-tournoi.png)

### Fiche d'un Pokémon

Part des équipes qui l'alignent, winrate avec son intervalle de confiance, attaques, objets, talents et coéquipiers les plus joués dans le format.

![Fiche d'un Pokémon](app-fiche.png)

### Saisie d'un tournoi local

Après connexion, l'utilisateur saisit un tournoi : « vainqueur seul » (une ligne) ou classement jusqu'au top 16. Le format se choisit dans une liste, et les champs Pokémon proposent les Pokémon déjà connus ; le service refuse un format ou un Pokémon inconnu.

![Saisie d'un tournoi local](app-saisie.png)

### Créateur d'équipe

Avec Incineroar et Rillaboom choisis, le créateur propose trois Pokémon à ajouter (avec la raison de chaque proposition et le winrate de la paire), les équipes de tournoi les plus proches, puis les statistiques de base et les winrates (plus bas sur la page).

![Créateur d'équipe avec ses suggestions](app-createur.png)

![Créateur d'équipe sur GKE](gke-createur.png)

La page Face-à-face et la fiabilité des winrates sont décrites section 8 : leurs captures ont été prises le 1er décembre sur le même minikube, après un scraping de 105 tournois M-C et un entraînement du modèle par le CronJob `entrainement`.

### Déploiement sur GKE

Le 18 novembre 2026, nous avons déployé la version 0.8.0 sur Google Kubernetes Engine avec Terraform (`infra/gke/`, projet `pokemon-tournaments`, zone `europe-west1-b`), puis installé ingress-nginx et appliqué les mêmes manifestes que sur minikube (`kubectl apply -k k8s/`).

- **3 nœuds `e2-medium`** : avec 2 nœuds, les pods système de GKE laissent trop peu de CPU et des pods restent en `Pending`.
- **Smoke test** `k8s/smoke-test.sh` : 19 vérifications sur 19 réussies (le script actuel en fait 27) (pods prêts, gateway en HTTPS, `/internal/` fermé, NetworkPolicy, droits des comptes de service, utilisateur non-root).
- **Capture `gke-cluster.png`** : les trois nœuds, l'équilibreur de charge d'ingress-nginx avec son adresse publique, les pods, services, Ingress et CronJob du namespace `pokemon`, puis un `curl` sur cette adresse publique qui répond 200.

![Cluster GKE : nœuds, adresse publique, pods et réponse 200](gke-cluster.png)

- **Captures de pages** (`gke-liste.png`, `gke-tournoi.png`, `gke-createur.png`) : elles ont été prises par un tunnel `kubectl port-forward` vers les pods GKE, parce que l'antivirus de la machine de capture bloque le certificat auto-signé dans le navigateur. Elles montrent bien l'application qui tourne sur GKE, mais l'accès public depuis Internet n'est démontré que par le `curl` de `gke-cluster.png`.
- **Destruction** : le cluster a été supprimé par `terraform destroy` après les captures. Il coûte environ 0,15 $ de l'heure (trois nœuds, équilibreur de charge, disques), et tant qu'il tourne l'application est joignable depuis Internet.

### Minikube : vérifications de sécurité

Vérifiées sur minikube le 15 octobre (commandes du README), avec la version de l'époque ; le smoke test rejoue la plupart d'entre elles aujourd'hui (réseau, `/internal/`, redirection HTTPS, lecture des secrets par les comptes de service), mais pas la persistance après suppression du pod MySQL.

| Vérification | Résultat |
|---|---|
| Le frontend joint MySQL (3306) | Refusé : `TimeoutError` |
| Le `tournament-service` joint MySQL | Autorisé |
| Le frontend joint le port gRPC du `tournament-service` (50051) | Refusé : `TimeoutError` |
| `kubectl auth can-i` (secrets et pods) pour les comptes de service du frontend et du `tournament-service` | `no` (le smoke test vérifie la lecture des secrets pour les quatre comptes) |
| `POST https://pokemon.local/internal/import` | 404 |
| `http://pokemon.local/` | Redirigé vers HTTPS (308) |
| Suppression du pod MySQL | 25 tournois avant, 25 après |

## 6. Qualité et tests

- **CI GitHub Actions** sur chaque PR :
  - lint et format avec ruff ;
  - `kubectl kustomize`, puis Trivy sur les manifestes rendus (aucune alerte HIGH ou CRITICAL) ;
  - `terraform fmt` et `validate` ;
  - tests des quatre services, sur une vraie base MySQL jetable ;
  - construction des quatre images, scannées par Trivy (aucune faille HIGH ou CRITICAL qui a un correctif) ;
  - déploiement complet sur un cluster kind jetable, vérifié par `k8s/smoke-test.sh` (gateway en HTTPS, `/internal/` fermé, NetworkPolicy, droits des comptes de service, conteneurs non-root, Pod Security).
- **225 tests** : 111 pour le `tournament-service`, 23 pour le `user-service`, 39 pour le scraper, 52 pour le frontend (comptés sur la version v1.0.1, tous passés sur une base MySQL de test). Le scraper n'appelle jamais les vrais sites pendant les tests : il utilise des réponses enregistrées de Limitless et de PokéAPI.
- **Une branche et une PR par tâche**, CI verte avant fusion.
- **Vérification « comme le correcteur »** : clone propre, tests verts, `docker compose up --build`, import d'un tournoi par gRPC, pages, inscription et connexion vérifiées (cases cochées dans [`docs/05-checklist-conformite.md`](../05-checklist-conformite.md)).

## 7. Choix et limites

- **Source des tournois** : l'API JSON publique de Limitless, plus stable que du HTML. Une seconde de pause entre deux requêtes et un `User-Agent` explicite.
- **Tous les joueurs sont enregistrés, seul le top 16 est affiché** : sinon les winrates ne seraient calculés que sur des joueurs qui ont gagné.
- **Pokémon légaux** : ceux joués dans les tournois scrapés du format courant. C'est plus simple que de recopier le règlement, et cela suit ses changements.
- **Sécurité** : pas de mTLS (voir la section 2). Le trafic interne, gRPC compris, n'est pas chiffré ; l'appel gRPC exige un jeton et seul le scraper peut joindre son port.
- **Front-end** : FastAPI et Jinja2, sans framework JavaScript, par simplicité. Le site n'a besoin que de pages rendues côté serveur ; un framework ajouterait une chaîne de build pour peu de gain.
- **Saisie locale** : elle est validée (le format et les Pokémon doivent déjà être connus de la base). C'est aussi une limite : un tournoi local ne peut pas introduire un format ni un Pokémon jamais vu dans les tournois scrapés.
- **Failles des images** : chaque image a une quarantaine de failles HIGH dans les paquets Debian de l'image Python de base, toutes sans correctif au 15 octobre. Seules les failles qui ont un correctif comptent. Elles bloquent la publication d'une version, mais pas les PR : l'image Python officielle est souvent reconstruite plusieurs jours après le correctif Debian, et une PR n'y pourrait rien. Une fois l'image de base mise à jour, reconstruire nos images suffit.
- **Gateway** : ingress-nginx n'est plus maintenu (dépôt archivé, dernière version `controller-v1.15.1` en mars 2026). C'est le seul composant exposé, et il ne recevra plus de correctifs de sécurité. Le remplacer par une implémentation de Gateway API serait la suite logique.
- **Images externes** : sprites (dépôt GitHub de PokéAPI) et drapeaux (flagcdn.com) sont chargés par le navigateur. Une URL de sprite qui ne vient pas de PokéAPI est refusée.

## 8. Apprentissage : winrates fiables, conseils d'équipe et effet des équipes

Méthode complète, formules et limites : [`docs/07-apprentissage.md`](../07-apprentissage.md).

L'objectif est de **conseiller le joueur pendant qu'il construit son équipe**. La prédiction des matchs ne sert qu'à retirer un biais : un Pokémon choisi par de bons joueurs gagne souvent grâce à eux.

- **Données** : les matchs des tournois scrapés dont les deux équipes sont connues. Au 10 novembre, la base minikube (24 tournois) était trop petite pour un modèle. Un téléchargement ponctuel de 94 tournois récents (dont 92 au format M-C) a donné 7 879 matchs utilisables en M-C.
- **Winrates fiables** : intervalle de Wilson à 95 %, winrate lissé par un prior Beta(5, 5) pour les classements, badge « peu de données » sous 30 matchs. Un 2-0 n'est plus présenté comme « 100 % » sans nuance : il s'affiche « 34–100 % · peu de données ».
- **Suggestions du créateur** : les Pokémon les plus souvent associés, dans les équipes du format, à ceux déjà choisis (co-occurrence lissée, classement de type Bayes naïf). Évaluation : sur les 501 équipes des 18 tournois les plus récents, on cache un Pokémon et on regarde s'il est dans les trois suggestions. Il y figure dans **53 %** des cas, contre 25 % pour les Pokémon les plus populaires et 16 % pour la première version, fondée sur le winrate des paires. Le winrate de chaque paire reste affiché, avec son intervalle, à titre indicatif.
- **Équipes proches** : à partir de deux Pokémon choisis, les 25 équipes de tournoi les plus proches de l'équipe en cours (similarité de Jaccard au carré) votent pour leurs autres Pokémon. Le créateur affiche aussi ces équipes.
- **Archétypes** : les équipes du format sont regroupées en 12 familles par k-means sphérique, recalculées par le CronJob `entrainement`. Le créateur dit à quelle famille ressemble l'équipe en cours, avec son winrate et sa part du format (voir `docs/07-apprentissage.md`, section 6). Les familles bougent avec la méta : environ 7 sur 12 sont stables d'une moitié des données à l'autre.
- **Modèle de matchs en deux étages** : le niveau des joueurs (Elo suivi d'un tournoi à l'autre) en décalage fixe, puis un poids par Pokémon appris par régression logistique L2 sans constante, écrite avec NumPy et SciPy. Un poids mesure donc l'apport du Pokémon à niveau égal. Une fuite de données a été trouvée et corrigée : dans le top cut, l'ordre des matchs suivait l'identifiant des joueurs et non le tableau.
- **Évaluation chronologique** (20 % de tournois les plus récents en test, 1 087 matchs) :

  | Modèle | log-loss | précision |
  |---|---|---|
  | pile ou face | 0,693 | 50 % |
  | Pokémon seuls (première version) | 0,698 | 50 % |
  | niveau seul (Elo) | **0,682** | 54,6 % |
  | niveau + Pokémon | 0,686 | 52,9 % |

  Effet des équipes à niveau égal : +0,004 de log-loss, intervalle à 95 % [−0,002 ; +0,009] (bootstrap par tournoi). **Une fois le niveau des joueurs connu, la composition de l'équipe n'apporte pas de gain mesurable** sur ces données. Une quinzaine d'autres pistes ont été mesurées (objets, talents, attaques, bilan du tournoi, LightGBM…) : aucune ne fait mieux. La méta change d'un tournoi à l'autre, et la moitié des joueurs n'ont joué qu'un tournoi.
  L'application le dit : la page Face-à-face donne une probabilité « à niveau de joueur égal » avec un avertissement tant que l'effet n'est pas mesurable, et les suggestions n'utilisent pas les poids du modèle.

- **Mise en production** : l'entraînement tourne dans un CronJob Kubernetes (`entrainement`, tous les jours à 7 h) avec la même image que le `tournament-service`, et écrit les poids et les mesures dans MySQL. L'API prédit en additionnant des poids, et toutes ses répliques lisent le même modèle.

![Créateur : Pokémon à ajouter et fiabilité des winrates](ml-createur-suggestions.png)

![Fiche d'un Pokémon avec l'intervalle de confiance du winrate](ml-fiche-fiabilite.png)

![Face-à-face à niveau égal, avec l'avertissement](ml-face-a-face.png)

- **Limites** : les suggestions suivent la méta (ce que les joueurs associent, pas ce qui gagne plus), faute d'effet mesurable des équipes. Le niveau des joueurs est approximatif pour les nouveaux joueurs. Le modèle additif ne voit pas les contres entre deux Pokémon. Les données viennent d'un seul site de tournois en ligne, sur un mois.

## 9. Labs Google

Captures individuelles du profil de chaque membre (colonne MLSD) et rapports sur les deux derniers labs : joints au PDF.
