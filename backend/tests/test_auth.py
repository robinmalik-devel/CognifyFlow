"""Token checks, using our own signing key in place of Microsoft's."""

import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from app import auth
from app.api import app

TENANT, CLIENT = "our-tenant", "our-api"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
CLAIMS = {
    "iss": f"https://login.microsoftonline.com/{TENANT}/v2.0",
    "aud": CLIENT,
    "oid": "asha-id",
    "name": "Asha",
    "scp": "access_as_user",
    "roles": ["Invoice.Review"],
}


@pytest.fixture(autouse=True)
def settings(monkeypatch):
    monkeypatch.setenv("ENTRA_TENANT_ID", TENANT)
    monkeypatch.setenv("ENTRA_CLIENT_ID", CLIENT)
    monkeypatch.setattr(auth, "get_signing_key", lambda token: KEY.public_key())


def check(changes=None, key=KEY, algorithm="RS256", expires_in=60):
    claims = CLAIMS | {"exp": time.time() + expires_in} | (changes or {})
    token = jwt.encode(claims, key, algorithm=algorithm)
    return auth.get_user(
        auth.HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)
    )


def test_valid_token_identifies_the_user():
    user = check()
    assert (user.id, user.name, user.roles) == ("asha-id", "Asha", ["Invoice.Review"])


@pytest.mark.parametrize(
    "problem",
    [
        {"changes": {"aud": "another-app"}},
        {"changes": {"iss": "https://login.microsoftonline.com/other-tenant/v2.0"}},
        {"expires_in": -60},
        {"key": OTHER_KEY},
        {"key": None, "algorithm": "none"},
        {"key": "a-secret-chosen-by-the-attacker!", "algorithm": "HS256"},
    ],
    ids=["audience", "tenant", "expired", "signature", "unsigned", "algorithm"],
)
def test_untrusted_tokens_are_refused(problem):
    with pytest.raises(auth.HTTPException) as error:
        check(**problem)
    assert error.value.status_code == 401


def test_token_without_our_scope_is_refused():
    with pytest.raises(auth.HTTPException) as error:
        check({"scp": "something_else"})
    assert error.value.status_code == 403


def test_every_route_requires_sign_in():
    # Not used as a context manager, so the database is never opened.
    client = TestClient(app)
    routes = [route for route in app.routes if isinstance(route, APIRoute)]
    assert len(routes) >= 7
    for route in routes:
        path = route.path.replace("{run_id}", "00000000-0000-0000-0000-000000000000")
        for method in route.methods:
            assert client.request(method, path).status_code == 401, (method, path)
