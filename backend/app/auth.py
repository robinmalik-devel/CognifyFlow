"""Who is calling the API, and what they may do.

The browser signs in with Microsoft Entra ID and sends us an access token: a
small JSON document signed by Microsoft. We never see a password. We check the
signature and that the token was issued by our directory, for this API.
"""

import logging
from functools import lru_cache
from typing import Annotated

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel

from app.config import require_env

logger = logging.getLogger(__name__)

MICROSOFT = "https://login.microsoftonline.com"
SCOPE = "access_as_user"
REVIEWER_ROLE = "Invoice.Review"


class User(BaseModel):
    id: str  # never changes, unlike a name or an email address
    name: str
    roles: list[str]


def get_user(
    credentials: Annotated[HTTPAuthorizationCredentials, Depends(HTTPBearer())],
) -> User:
    token = credentials.credentials
    tenant_id, client_id = require_env("ENTRA_TENANT_ID", "ENTRA_CLIENT_ID")
    try:
        claims = jwt.decode(
            token,
            get_signing_key(token),
            algorithms=["RS256"],  # fixed: never trust the token's own choice
            audience=client_id,  # meant for this API, not for another app
            issuer=f"{MICROSOFT}/{tenant_id}/v2.0",  # from our directory
            options={"require": ["exp", "iss", "aud", "oid"]},
        )
    except jwt.PyJWKClientConnectionError as error:
        logger.exception("Could not download Microsoft's signing keys")
        raise HTTPException(503, "Sign-in is temporarily unavailable.") from error
    except jwt.PyJWTError as error:
        logger.warning("Token refused: %s", error)
        raise HTTPException(
            401, "Please sign in again.", headers={"WWW-Authenticate": "Bearer"}
        ) from error

    # The scope says which APP may call us; roles say what the PERSON may do.
    if SCOPE not in claims.get("scp", "").split():
        raise HTTPException(403, "This app may not use the API.")
    return User(
        id=claims["oid"],
        name=claims.get("name") or claims.get("preferred_username") or claims["oid"],
        roles=claims.get("roles", []),
    )


def get_reviewer(user: Annotated[User, Depends(get_user)]) -> User:
    if REVIEWER_ROLE not in user.roles:
        raise HTTPException(403, "You need the Reviewer role to do this.")
    return user


def get_signing_key(token: str):
    return _key_client().get_signing_key_from_jwt(token).key


@lru_cache
def _key_client() -> jwt.PyJWKClient:
    """Downloads Microsoft's public keys and caches them. Microsoft changes its
    keys regularly, so they cannot be copied into our settings."""
    [tenant_id] = require_env("ENTRA_TENANT_ID")
    return jwt.PyJWKClient(f"{MICROSOFT}/{tenant_id}/discovery/v2.0/keys", timeout=5)
