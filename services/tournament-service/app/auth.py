import hmac
import os
from typing import Annotated

import jwt
from fastapi import Depends, Header, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

# Clé partagée avec le user-service : les jetons se vérifient ici, sans appel réseau.
JWT_SECRET = os.environ["JWT_SECRET"]  # absente : le service refuse de démarrer
if len(JWT_SECRET) < 32:
    raise RuntimeError("JWT_SECRET trop courte : 32 caractères minimum")

# Jeton partagé avec le scraper : il ferme les routes /internal/* à tout autre pod du cluster.
INTERNAL_TOKEN = os.environ["INTERNAL_TOKEN"]  # absent : le service refuse de démarrer
if len(INTERNAL_TOKEN) < 32:
    raise RuntimeError("INTERNAL_TOKEN trop court : 32 caractères minimum")

bearer = HTTPBearer(auto_error=False)


def internal_token_ok(value: str) -> bool:
    """Le jeton reçu est-il celui du scraper ? (comparaison à temps constant)"""
    return hmac.compare_digest(value.encode(), INTERNAL_TOKEN.encode())


def internal_only(x_internal_token: Annotated[str, Header()] = "") -> None:
    """Dépendance des routes /internal/* : 401 sans l'en-tête X-Internal-Token attendu."""
    if not internal_token_ok(x_internal_token):
        raise HTTPException(401, "jeton interne invalide")


def current_user_id(
    creds: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> int:
    """Id de l'utilisateur du jeton émis par le user-service, sinon 401."""
    if creds is None:
        raise HTTPException(
            401, "jeton manquant", headers={"WWW-Authenticate": "Bearer"}
        )
    try:
        claims = jwt.decode(
            creds.credentials,
            JWT_SECRET,
            algorithms=["HS256"],
            options={"require": ["sub", "exp"]},
        )
        return int(claims["sub"])
    except (jwt.InvalidTokenError, ValueError) as e:
        raise HTTPException(
            401, "jeton invalide", headers={"WWW-Authenticate": "Bearer"}
        ) from e
