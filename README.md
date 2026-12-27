# Pokémon Tournaments

Application web autour des résultats de tournois Pokémon : recensement des tournois par scraping, espace utilisateur pour saisir des tournois locaux, et créateur d'équipes avec statistiques de winrate. Projet de M1 (cours de programmation distribuée), réalisé en deux mois.

Binôme : Menad Acheraiou et Belgacem Smaali (Master 1 MLSD).

Liens : [Release v1.1.1](https://github.com/M1-MLSD-Belgacem-Menad/pokemon-tournaments/releases/tag/v1.1.1) · images Docker Hub [`belgacemmenad/pokemon-tournament`](https://hub.docker.com/r/belgacemmenad/pokemon-tournament), [`pokemon-user`](https://hub.docker.com/r/belgacemmenad/pokemon-user), [`pokemon-frontend`](https://hub.docker.com/r/belgacemmenad/pokemon-frontend), [`pokemon-scraper`](https://hub.docker.com/r/belgacemmenad/pokemon-scraper) · [rapport](docs/rapport/rapport.md)

> **Statut** : version rendue `v1.1.1` (deux textes du site corrigés en 1.1.1 ; Redis et entraîneur relié par des événements en 1.1.0 ; retouches d'affichage en 1.0.2 ; autoscaling horizontal des trois services sans état et script `demo.sh` en 1.0.3 ; 20 tournois importés par défaut avec Compose, `./demo.sh plus` et message quand les données manquent en 1.0.4). Les commandes de ce fichier ont été vérifiées le 1er décembre 2026 sur la v1.0.1 sur Docker Compose (clone propre), sur minikube (images Docker Hub) et sur GKE (`k8s/smoke-test.sh` : 27 vérifications sur 27) ; puis le 2 décembre sur la v1.0.4 sur minikube avec `demo.sh` (étape metrics-server comprise, smoke test 30/30, montée en charge des HPA), et le 25 décembre sur la v1.1.0 avec `demo.sh`, sur Docker Compose et sur un minikube neuf (smoke test 38/38). Services : `tournament-service` (tournois, Pokémon, statistiques, modèle de matchup), `user-service` (inscription, connexion, JWT), `scraper` (Limitless, import par gRPC, puis enrichissement par PokéAPI), `frontend` (pages HTML). Déploiement : Docker Compose, manifestes Kubernetes (Ingress HTTPS, HorizontalPodAutoscaler, CronJob `scraper`, Redis et Deployment `entraineur`, NetworkPolicy, Pod Security), cluster GKE par Terraform, CI GitHub Actions et publication sur Docker Hub.

## Documentation

| Document | Contenu |
|---|---|
| [00-exploration.md](docs/00-exploration.md) | Fichiers lus et ignorés pour établir cette documentation |
| [01-cahier-des-contraintes.md](docs/01-cahier-des-contraintes.md) | Toutes les contraintes du sujet, avec leur source, et les points ambigus |
| [02-architecture.md](docs/02-architecture.md) | Composants, API, schéma de base de données évolutif, flux, déploiement |
| [03-plan-de-developpement.md](docs/03-plan-de-developpement.md) | Organisation, calendrier sur 9 semaines (14 oct. – 15 déc.), risques |
| [04-guide-de-contribution.md](docs/04-guide-de-contribution.md) | Workflow GitHub, conventions de code, de commit et de test |
| [05-checklist-conformite.md](docs/05-checklist-conformite.md) | Liste à cocher avant le rendu |
| [06-plan-par-etapes.md](docs/06-plan-par-etapes.md) | Les 13 étapes de réalisation, avec résultat attendu et critère de réussite |
| [07-apprentissage.md](docs/07-apprentissage.md) | Winrates fiables, suggestions du créateur, modèle de matchs et archétypes : méthode et mesures |
| [08-evenements.md](docs/08-evenements.md) | Événements Redis entre le `tournament-service` et l'entraîneur (palier 15) |
| [rapport/rapport.md](docs/rapport/rapport.md) ([PDF](docs/rapport/rapport.pdf)) | Mini rapport du rendu : paliers atteints, architecture, captures d'écran |

## Fonctionnalités

1. **Recensement des tournois** : résultats (top 16 minimum) et équipes, récupérés par scraping ; données Pokémon enrichies progressivement (noms, types, attaques, talents, objets, statistiques).
2. **Espace utilisateur** : inscription, connexion, saisie d'un tournoi local (vainqueur seul ou top 16).
3. **Créateur d'équipes** : Pokémon légaux du format courant, winrates par combinaison et par matchup.

## Stack

| Élément | Choix | Origine |
|---|---|---|
| Langage | Python | Plan de projet |
| API | FastAPI (REST), gRPC pour l'import des tournois | Sujet : REST/gRPC ; FastAPI = recommandation |
| Base de données | MySQL | Plan de projet |
| Conteneurs | Docker, Docker Compose | Sujet et plan |
| Orchestration | Kubernetes (minikube), Ingress | Sujet (imposé) |
| Événements | Redis (liste) | Sujet (palier 15) |
| Scraping | requests (API JSON de Limitless) | Plan : scraping Python ; bibliothèque = recommandation |
| Versioning, CI | GitHub, GitHub Actions | Plan : GitHub ; Actions = recommandation |

## Architecture en bref

Trois services Python et un frontend derrière une gateway Ingress : `tournament-service` (tournois, Pokémon, statistiques), `user-service` (comptes, JWT), `scraper` (CronJob qui alimente le `tournament-service` par gRPC), `frontend` (pages HTML). Un serveur MySQL avec un schéma par service. Après chaque nouveau tournoi importé, le `tournament-service` publie un événement `TournoiImporte` dans une liste Redis ; l'`entraineur` (même image que le `tournament-service`, autre commande) le lit et recalcule le modèle de matchs et les archétypes, une fois par lot d'imports. Détails dans [02-architecture.md](docs/02-architecture.md) et [08-evenements.md](docs/08-evenements.md).

## Démarrage rapide (une commande)

Pour essayer l'application sans lire la suite : il suffit de Git, de Docker (Docker Desktop sous Windows et macOS) et d'`openssl` (déjà présent sous macOS, dans Git Bash et dans la plupart des distributions Linux). Le script `demo.sh` crée `.env` avec des valeurs aléatoires, tire les images Docker Hub de la version fixée dans `k8s/kustomization.yaml` (`amd64` et `arm64`), démarre l'application, importe les derniers tournois puis attend que l'entraîneur ait recalculé le modèle de matchup.

```bash
git clone https://github.com/M1-MLSD-Belgacem-Menad/pokemon-tournaments.git
cd pokemon-tournaments
./demo.sh compose     # Docker Compose, puis http://localhost:8080
./demo.sh minikube    # variante Kubernetes (minikube, kubectl et curl en plus) : smoke test, puis https://pokemon.local
./demo.sh plus        # importe les 50 derniers tournois (./demo.sh plus 80 : les 80 derniers), puis attend le réentraînement
./demo.sh stop        # arrête et supprime ce que le script a lancé (le .env est gardé)
```

Sous Windows, lancer le script depuis Git Bash (installé avec Git) : `bash demo.sh compose`. Avec Compose, l'application occupe environ 600 Mo de mémoire ; la variante minikube crée un cluster de 4 Go (donner 6 Go à Docker Desktop sur une machine à 8 Go). Le script utilise ses propres noms (projet Compose et cluster minikube `pokemon-demo`) : une pile lancée à la main ou un cluster minikube existant ne sont pas touchés. Les sections suivantes détaillent les mêmes étapes à la main.

## Prérequis

- Git
- Docker Desktop (ou Docker Engine + plugin Compose)
- Pour Kubernetes : minikube (testé avec la 1.39) et kubectl ; sous Windows, Git Bash pour `k8s/smoke-test.sh` ; sous macOS, `brew install minikube` installe les deux
- Python 3.12 et [uv](https://docs.astral.sh/uv/) seulement pour développer hors conteneur (tests, lint)

## Installation

```bash
git clone https://github.com/M1-MLSD-Belgacem-Menad/pokemon-tournaments.git
cd pokemon-tournaments
cp .env.example .env        # puis renseigner les mots de passe, la clé JWT et le jeton interne
```

Sous Windows PowerShell : `Copy-Item .env.example .env`.

Les mots de passe ne doivent pas rester vides, et ne contenir que des lettres et des chiffres (le script d'initialisation de MySQL refuse les autres). Pour en générer un (à coller dans `.env`, un par variable ; les clés `JWT_SECRET` et `INTERNAL_TOKEN`, deux valeurs différentes, en demandent 32 caractères au moins) :

```bash
docker run --rm python:3.12-slim python -c "import secrets; print(secrets.token_hex(16))"
```

Si MySQL refuse un mot de passe au premier démarrage, son volume reste à moitié initialisé et l'initialisation n'est pas refaite : corriger `.env`, puis `docker compose down -v` (sur Kubernetes, supprimer le namespace `pokemon` et, sur minikube, le dossier du volume : voir [la section minikube](#déploiement-sur-kubernetes-minikube)).

Un `.env` ancien, sans `INTERNAL_TOKEN`, bloque le `tournament-service` en `CreateContainerConfigError` (clé absente du Secret) : ajouter la variable au `.env`, puis recréer le Secret et redémarrer les pods :

```bash
kubectl -n pokemon delete secret app-secrets
kubectl -n pokemon create secret generic app-secrets --from-env-file=.env
kubectl -n pokemon rollout restart deployment tournament-service
```

## Lancement avec Docker Compose (développement)

```bash
docker compose up --build
```

| URL | Service |
|---|---|
| http://localhost:8080 | Frontend |
| http://localhost:8001/docs | API tournois (Swagger) |
| http://localhost:8002/docs | API utilisateurs (Swagger) |

Les ports ne sont publiés que sur `127.0.0.1` : les services ne sont pas joignables depuis le reste du réseau.

Lancer un scraping à la main :

```bash
docker compose run --rm --build scraper          # tournois récents, puis types et statistiques (PokéAPI)
docker compose run --rm --build scraper enrich   # seulement l'enrichissement PokéAPI
```

Le modèle de matchup est réentraîné par le service `entraineur` environ 30 secondes après le dernier tournoi importé (événements Redis, [08-evenements.md](docs/08-evenements.md)). Le suivre, ou le relancer à la main en écrivant un événement avec `redis-cli` :

```bash
docker compose logs -f entraineur
docker compose exec redis redis-cli LPUSH evenements manuel
docker compose exec redis redis-cli LRANGE evenements 0 -1   # événements en attente
```

`--build` reconstruit l'image du scraper si son code a changé : `docker compose up --build` ne le fait pas, le scraper n'étant lancé qu'à la demande.

Si la base a été créée avant l'étape 7 (sans `user_db`), repartir d'une base vide une fois avec `docker compose down -v` : les bases et leurs comptes ne sont créés qu'au premier démarrage de MySQL. Cela permet aussi de ré-importer en entier les tournois importés quand seul le top 16 était enregistré (le scraper ignore un tournoi déjà en base).

Arrêter, et supprimer les données avec `-v` :

```bash
docker compose down        # garde la base
docker compose down -v     # repart d'une base vide
```

## Déploiement sur Kubernetes (minikube)

Les images sont tirées de Docker Hub (`belgacemmenad/pokemon-<service>`), dans la version fixée par `k8s/kustomization.yaml`. Celles de la version rendue sont déjà publiées : rien à construire pour la tester. Après un changement de version, il faut d'abord [la publier](#publier-une-version).

```bash
# Calico applique les NetworkPolicy (le réseau par défaut de minikube les ignore).
# Un cluster créé sans Calico garde son réseau : le recréer avec minikube delete.
# Sur une machine à 8 Go : donner 6 Go à Docker Desktop (Settings > Resources) et ajouter --memory=4096.
minikube start --cni=calico
minikube addons enable ingress
# metrics-server : les HorizontalPodAutoscaler (k8s/hpa.yaml) lisent la charge CPU des pods.
minikube addons enable metrics-server
# Sans cette attente, le premier kubectl apply -k échoue (le webhook de l'Ingress n'est pas encore prêt).
kubectl -n ingress-nginx rollout status deployment/ingress-nginx-controller --timeout=300s

kubectl apply -f k8s/namespace.yaml
# Mots de passe, clé JWT et jeton interne repris du .env de Compose : ils ne sont jamais dans le dépôt.
kubectl -n pokemon create secret generic app-secrets --from-env-file=.env
# Certificat HTTPS auto-signé pour pokemon.local (tls.key et tls.crt ne sont pas versionnés).
docker run --rm -v "${PWD}:/out" -w /out alpine/openssl:3.5.8 req -x509 -newkey rsa:2048 -nodes -days 365 -subj "/CN=pokemon.local" -addext "subjectAltName=DNS:pokemon.local" -keyout tls.key -out tls.crt
kubectl -n pokemon create secret tls pokemon-tls --cert=tls.crt --key=tls.key
kubectl apply -k k8s/

kubectl -n pokemon get pods,svc,pvc,ingress,cronjob
```

Au premier lancement, les pods `tournament-service` restent en `Init` le temps que MySQL s'initialise. Les données survivent à `kubectl -n pokemon delete pod -l app=mysql` (volume persistant). Comme avec Compose, les bases et leurs comptes ne sont créés qu'au premier démarrage : un cluster déployé avant l'étape 7 repart de zéro avec `kubectl delete namespace pokemon`, puis les commandes ci-dessus.

Sur minikube, supprimer le namespace n'efface pas toujours les données : si minikube a été redémarré depuis la création du volume, son provisioner ne reconnaît plus le volume et laisse le dossier sur le nœud, que le prochain volume `mysql-data` réutilise tel quel (anciennes données, anciens mots de passe). Pour repartir vraiment d'une base vide :

```bash
kubectl delete namespace pokemon
minikube ssh -- sudo rm -rf /tmp/hostpath-provisioner/pokemon   # dossier des volumes du namespace sur le nœud
```

L'application répond sur https://pokemon.local. Il faut faire pointer ce nom vers le cluster dans le fichier hosts (`C:\Windows\System32\drivers\etc\hosts` sous Windows, `/etc/hosts` ailleurs) : `127.0.0.1 pokemon.local` sous Windows ou macOS avec `minikube tunnel` lancé dans un autre terminal (pilote Docker), sinon l'adresse donnée par `minikube ip`. Le navigateur prévient que le certificat est auto-signé : l'accepter une fois. Le HTTP est redirigé vers le HTTPS. L'Ingress envoie `/api/auth` au `user-service`, le reste de `/api` au `tournament-service` et tout le reste au frontend ; `/internal/` (l'import) n'est pas exposé hors du cluster.

Sous macOS, ces deux étapes demandent le mot de passe de la session (ports 80 et 443, fichier système), et le tunnel doit rester ouvert pendant les tests :

```bash
echo "127.0.0.1 pokemon.local" | sudo tee -a /etc/hosts   # une seule fois
minikube tunnel                                           # dans un autre terminal, demande le mot de passe
```

Autoscaling : `k8s/hpa.yaml` fait varier de 2 à 4 pods le frontend, le `tournament-service` et le `user-service` (cible : 70 % des requests CPU, lue par metrics-server ; `kubectl -n pokemon get hpa`, les pourcentages apparaissent après une minute environ). Les Deployments n'ont donc pas de `replicas` : le HPA en est seul maître, et un `kubectl apply` en pleine charge ne ramène pas le nombre de pods à 2. Au premier apply (cluster neuf, ou mise à jour d'une version qui fixait `replicas: 2`), chaque Deployment démarre ou passe brièvement à 1 pod, puis le HPA remonte à 2 en une quinzaine de secondes. Attention : `kubectl scale --replicas=0` désactive le HPA jusqu'au prochain `scale` vers une valeur non nulle.

Le scraper tourne chaque jour à 6 h, heure de Paris (CronJob) ; le modèle de matchup est réentraîné juste après par l'`entraineur`, à partir des événements Redis de l'import. Pour lancer le scraper tout de suite :

```bash
kubectl -n pokemon create job --from=cronjob/scraper scraper-manuel
kubectl -n pokemon logs -f job/scraper-manuel
kubectl -n pokemon delete job scraper-manuel   # avant de le relancer
```

L'entraînement se relance à la main par un événement : `kubectl -n pokemon exec deploy/redis -- redis-cli LPUSH evenements manuel`, puis `kubectl -n pokemon logs -f deploy/entraineur`.

Pour tester des images construites en local sans passer par Docker Hub : `minikube image build -t belgacemmenad/pokemon-tournament:<version> services/tournament-service` (`<version>` : celle de `k8s/kustomization.yaml` ; idem pour `pokemon-user` avec `services/user-service`, `pokemon-frontend` et `pokemon-scraper`), avant `kubectl apply -k k8s/`.

### Sécurité du cluster

- Pod Security Admission en profil `restricted` sur le namespace (`k8s/namespace.yaml`) : l'API refuse tout pod qui tournerait en root, avec élévation de privilèges, capacités Linux ou sans profil seccomp.
- Tous les conteneurs sans root (`nobody`, `mysql` pour MySQL, `redis` pour Redis), avec un système de fichiers racine en lecture seule. MySQL n'écrit que dans son volume et dans trois dossiers temporaires (`emptyDir`).
- Requêtes et limites de CPU et de mémoire sur chaque conteneur, calées sur l'usage mesuré (commentaires dans les manifestes).
- Un ServiceAccount par service (l'entraîneur partage celui du `tournament-service`), sans aucun droit sur l'API Kubernetes (aucun service ne l'appelle) et sans jeton monté ; un compte `lecteur` (Role en lecture seule sur les pods, leurs logs, les services et les déploiements, pas les secrets) illustre le moindre privilège pour un humain ou un outil de supervision (`k8s/rbac.yaml`).
- Routes `/internal/*` et appel gRPC `Import` du `tournament-service` fermés par un jeton (`INTERNAL_TOKEN`, en-tête `X-Internal-Token` en REST, métadonnée `x-internal-token` en gRPC, comparaison à temps constant), en plus de l'Ingress qui n'expose pas `/internal/`. La NetworkPolicy limite le port gRPC au scraper, mais elle n'est appliquée qu'avec un réseau qui la gère (Calico sur minikube) : le jeton protège même sans.
- Connexion limitée à 20 requêtes par minute et par adresse IP, avec une rafale tolérée de 20 requêtes de plus (Ingress `gateway-auth`, annotations `limit-rpm` et `limit-burst-multiplier` d'ingress-nginx), au-delà 503 ; la limite couvre `POST /api/auth/login` et la page `/login` du frontend, qui appelle le même service, avec un compteur commun.
- NetworkPolicy (`k8s/network-policies.yaml`) : tout trafic entrant est refusé, sauf MySQL depuis le `tournament-service`, le `user-service` et l'`entraineur`, Redis depuis le `tournament-service` et l'`entraineur`, le `tournament-service` depuis le frontend, le scraper et l'Ingress, le `user-service` depuis le frontend et l'Ingress, le frontend depuis l'Ingress.
- Trivy dans la CI : les manifestes rendus ne doivent avoir aucune alerte HIGH ou CRITICAL, et chaque image aucune faille HIGH ou CRITICAL qui a un correctif.

Vérifications :

```bash
# Le frontend ne joint pas MySQL (TimeoutError), le tournament-service si (pas d'erreur).
kubectl -n pokemon exec deploy/frontend -- .venv/bin/python -c "import socket; socket.create_connection(('mysql', 3306), timeout=3)"
kubectl -n pokemon exec deploy/tournament-service -- .venv/bin/python -c "import socket; socket.create_connection(('mysql', 3306), timeout=3)"
# Aucun droit sur l'API Kubernetes : « no » (le compte `lecteur` peut seulement lire : `list pods` donne « yes », `get secrets` « no »).
kubectl auth can-i --as=system:serviceaccount:pokemon:frontend get secrets -n pokemon
kubectl auth can-i --as=system:serviceaccount:pokemon:tournament-service list pods -n pokemon
# L'import reste fermé depuis l'extérieur : 404 (curl.exe sous PowerShell).
curl -k -X POST https://pokemon.local/internal/import
# Le port gRPC n'accepte que le scraper : le frontend obtient un TimeoutError.
kubectl -n pokemon exec deploy/frontend -- .venv/bin/python -c "import socket; socket.create_connection(('tournament-service', 50051), timeout=3)"
```

Les mêmes vérifications, plus les routes de la gateway (HTTPS, redirection du HTTP, `/internal/` fermé, limite de débit de la connexion), les HorizontalPodAutoscaler et les événements Redis, en une commande et sans fichier hosts ni tunnel : `k8s/smoke-test.sh` (sous Windows, avec Git Bash : `bash k8s/smoke-test.sh`). Il marche sur n'importe quel cluster visé par `kubectl` (minikube, GKE) et renvoie un code d'erreur si une vérification échoue. La CI le lance à chaque PR sur un cluster kind jetable (job `deploy`).

## Déploiement sur GKE (Terraform)

Palier « cloud » : `infra/gke/` crée un cluster Google Kubernetes Engine avec Terraform, puis on y applique **les mêmes manifestes** que sur minikube. Seul le cluster change : les NetworkPolicy sont appliquées par Dataplane V2 (à la place de Calico), et la gateway reçoit une IP publique (Service `LoadBalancer`). Dernière version testée sur GKE : la 1.0.1 (1er décembre, smoke test 27/27). L'autoscaling, Redis et l'entraîneur, ajoutés ensuite, sont vérifiés sur minikube et sur kind (CI).

Il faut un projet Google Cloud avec la facturation activée (crédits d'essai ou des labs), et les images de la version de `k8s/kustomization.yaml` publiées sur [Docker Hub](#publier-une-version). Coût indicatif : trois nœuds `e2-medium`, un équilibreur de charge et des disques, soit environ 0,15 $ de l'heure (moins de 1 $ pour une séance de captures). Avec deux nœuds, les pods système de GKE laissent trop peu de CPU et des pods restent en `Pending`. Le plan de contrôle d'un cluster zonal est couvert par le crédit mensuel gratuit de GKE. **Détruire le cluster après les captures** : tant qu'il tourne, l'application est joignable par l'adresse publique de l'équilibreur (limité à votre adresse IP, voir plus bas).

Sous Windows (PowerShell), une seule fois, installer les outils :

```powershell
winget install Hashicorp.Terraform
winget install Google.CloudSDK
```

Puis, dans une **nouvelle** fenêtre PowerShell (pour que `gcloud` et `terraform` soient trouvés), depuis la racine du dépôt :

```powershell
gcloud components install gke-gcloud-auth-plugin kubectl   # relancer dans un PowerShell administrateur si elle échoue faute de droits
gcloud auth login
gcloud auth application-default login   # identifiants utilisés par Terraform
gcloud auth application-default set-quota-project <id-du-projet>
# Projet neuf : Terraform a besoin de ces deux API pour activer celle de GKE.
gcloud services enable cloudresourcemanager.googleapis.com serviceusage.googleapis.com --project <id-du-projet>
cd infra\gke
Copy-Item terraform.tfvars.example terraform.tfvars
```

Mettre l'identifiant du projet dans `infra\gke\terraform.tfvars` (non versionné), puis créer le cluster (environ 10 minutes, `terraform apply` demande de taper `yes`) :

```powershell
terraform init
terraform apply
terraform output -raw kubectl_credentials | Invoke-Expression   # kubectl vise maintenant GKE
cd ..\..
```

`infra/gke/.terraform.lock.hcl` (versions exactes des fournisseurs) est déjà versionné : ne le committer de nouveau que si `terraform init` le modifie.

La gateway : le même contrôleur ingress-nginx que l'addon de minikube, en version figée. Le projet ingress-nginx a arrêté sa maintenance en 2026 ; on limite donc l'équilibreur de charge à sa propre adresse IP.

```powershell
kubectl apply -f https://raw.githubusercontent.com/kubernetes/ingress-nginx/controller-v1.15.1/deploy/static/provider/cloud/deploy.yaml
kubectl -n ingress-nginx rollout status deployment/ingress-nginx-controller --timeout=300s
$ip = Invoke-RestMethod https://api.ipify.org
"spec: {loadBalancerSourceRanges: [$ip/32]}" | Set-Content lb.yaml
kubectl -n ingress-nginx patch svc ingress-nginx-controller --patch-file lb.yaml
Remove-Item lb.yaml
kubectl -n ingress-nginx get svc ingress-nginx-controller --watch   # attendre l'EXTERNAL-IP, puis Ctrl+C
```

Ensuite, les commandes de la section minikube à partir de `kubectl apply -f k8s/namespace.yaml` (secrets, certificat, `kubectl apply -k k8s/`), et la vérification de la [sécurité du cluster](#sécurité-du-cluster). Dans le fichier hosts, `pokemon.local` pointe vers l'EXTERNAL-IP : `34.x.x.x pokemon.local`.

Sous macOS ou Linux, les mêmes étapes en bash, depuis la racine du dépôt (outils installés avec Homebrew sous macOS ; Terraform vient du dépôt de HashiCorp, Homebrew ne le fournit plus) :

```bash
brew install --cask gcloud-cli                                 # macOS
brew tap hashicorp/tap && brew install hashicorp/tap/terraform # macOS
gcloud components install gke-gcloud-auth-plugin
export PATH="$(brew --prefix)/share/google-cloud-sdk/bin:$PATH"  # macOS : sinon le plugin n'est pas trouvé (à mettre aussi dans ~/.zshrc)
gcloud auth login
gcloud auth application-default login
gcloud auth application-default set-quota-project <id-du-projet>
gcloud services enable cloudresourcemanager.googleapis.com serviceusage.googleapis.com --project <id-du-projet>
cd infra/gke
cp terraform.tfvars.example terraform.tfvars   # y mettre l'identifiant du projet
terraform init
terraform apply
eval "$(terraform output -raw kubectl_credentials)"   # kubectl vise maintenant GKE
cd ../..
kubectl apply -f https://raw.githubusercontent.com/kubernetes/ingress-nginx/controller-v1.15.1/deploy/static/provider/cloud/deploy.yaml
kubectl -n ingress-nginx rollout status deployment/ingress-nginx-controller --timeout=300s
ip=$(curl -s https://api.ipify.org)
kubectl -n ingress-nginx patch svc ingress-nginx-controller -p "{\"spec\":{\"loadBalancerSourceRanges\":[\"$ip/32\"]}}"
kubectl -n ingress-nginx get svc ingress-nginx-controller --watch   # attendre l'EXTERNAL-IP, puis Ctrl+C
```

Le fichier hosts se modifie comme pour minikube : `echo "<EXTERNAL-IP> pokemon.local" | sudo tee -a /etc/hosts`.

Pour tout supprimer, dans cet ordre. Le disque de MySQL et l'équilibreur de charge ne sont supprimés que par le cluster lui-même : s'il disparaît avant eux, ils restent facturés.

```powershell
kubectl delete namespace pokemon
kubectl wait --for=delete pv --all --timeout=300s   # le disque de MySQL est supprimé
kubectl delete -f https://raw.githubusercontent.com/kubernetes/ingress-nginx/controller-v1.15.1/deploy/static/provider/cloud/deploy.yaml
cd infra\gke
terraform destroy
cd ..\..
kubectl config use-context minikube   # kubectl vise de nouveau minikube
```

Sous macOS ou Linux, mêmes commandes avec `cd infra/gke` et `cd ../..`.

## Publier une version

Au push d'un tag `v*`, si le lint, les tests et le déploiement de vérification passent, la CI construit les images et les publie sur Docker Hub avec la version du tag (`v0.1.0` donne `pokemon-tournament:0.1.0`). Chaque image existe en `amd64` (PC, GKE) et en `arm64` (Mac Apple Silicon) : Docker et Kubernetes tirent automatiquement la variante du processeur. Il faut une fois les secrets GitHub `DOCKERHUB_USERNAME` (le compte Docker Hub en minuscules, le même que dans `k8s/kustomization.yaml`) et `DOCKERHUB_TOKEN` (*Settings > Secrets and variables > Actions*).

```bash
git tag v<version>        # par exemple v1.1.1, la version de k8s/kustomization.yaml
git push origin v<version>
```

## Usage

Les pages du frontend (menu en haut) :

1. **Tournois** (`/`) : liste des tournois importés, du plus récent au plus ancien. Un clic ouvre le détail : podium avec les équipes complètes (objets, talents, attaques), top 16 avec drapeaux et sprites. Un clic sur un Pokémon ouvre sa **fiche** (`/pokemon/<nom>`) : usage, winrate avec intervalle de confiance, attaques, objets, talents et coéquipiers les plus joués.
2. **Créer une équipe** (`/builder`) : choisir jusqu'à 6 Pokémon légaux du format. Le site affiche leurs statistiques et winrates, propose les trois Pokémon à ajouter, montre les équipes de tournoi les plus proches et l'archétype de l'équipe. Après connexion, l'équipe peut être enregistrée.
3. **Face-à-face** (`/versus`) : probabilité de victoire d'une équipe contre une autre à niveau de joueur égal, d'après le modèle entraîné par l'`entraineur`. Tant qu'aucun entraînement n'a eu lieu, la page l'indique.
4. **Inscription** et **Connexion** (`/register`, `/login`), puis **Saisir un tournoi** (`/tournaments/new`) : « vainqueur seul » ou « top 16 », avec joueurs et Pokémon ; le format et les Pokémon doivent déjà être connus de la base.

Sans tournoi importé, les pages sont vides : lancer d'abord le scraper. Le modèle de matchs (3 tournois et 200 matchs du format au moins) et les archétypes (500 équipes au moins) demandent assez de données : l'`entraineur` les recalcule après chaque import, et `./demo.sh plus` pour importer davantage de tournois. Avec peu de tournois, les winrates portent le badge « peu de données » et la page Face-à-face affiche en général un avertissement.

## Tests

Les tests du `tournament-service` et du `user-service` utilisent une base MySQL jetable sur le port 3307 ; ceux du `tournament-service` aussi un Redis jetable sur le port 6379 :

```bash
docker run --rm -d -p 3307:3306 -e MYSQL_ROOT_PASSWORD=test -e MYSQL_DATABASE=tournament_test --name mysql-test mysql:8.4
docker run --rm -d -p 6379:6379 --name redis-test redis:8.12-alpine
until docker exec mysql-test mysql -uroot -ptest -e "SELECT 1" tournament_test >/dev/null 2>&1; do sleep 2; done
cd services/tournament-service   # ou services/user-service
uv sync
uv run pytest
docker stop mysql-test redis-test
```

Sous Windows, les tests gRPC du `tournament-service` échouent si le chemin du dossier du projet contient un caractère non ASCII (accent, par exemple) : cloner le dépôt dans un dossier au chemin simple.

## Décisions de cadrage (14 octobre 2026)

Master MLSD, rendu le 3 janvier 2027 (le 27 décembre 2026 dans le premier sujet), début le 14 octobre. Kubernetes intégré. Python partout où le choix est libre. Format VGC en double, règlement en vigueur. Tous les joueurs et tous les matchs sont enregistrés, le top 16 est affiché ; combinaisons = paires de Pokémon. Enrichissement par API publique (PokéAPI). Frontend FastAPI + Jinja2. Le détail est dans le [cahier des contraintes](docs/01-cahier-des-contraintes.md#7-points-ambigus-contradictoires-ou-manquants).

## Auteurs

Menad Acheraiou et Belgacem Smaali (binôme, Master 1 MLSD).
