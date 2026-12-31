import base64
import hashlib
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.responses import RedirectResponse
from utils import Request, Response

from fastapi_sso import AnyOAuthSSO, OpenID, SSOLoginError


def cookie_value(response: RedirectResponse, name: str) -> str:
    prefix = f"{name}="
    for header in response.headers.getlist("set-cookie"):
        if header.startswith(prefix):
            return header[len(prefix) :].split(";", 1)[0]
    raise AssertionError(f"Cookie {name!r} was not set")


def make_recording_client(profile: dict, token_response: dict):
    class RecordingAsyncClient:
        def __init__(self):
            self.headers = {}
            self.posts = []
            self.gets = []

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def post(self, url, **kwargs):
            self.posts.append((url, kwargs))
            return Response(url=url, json_content=token_response, headers={"content-type": "application/json"})

        async def get(self, url, **kwargs):
            self.gets.append((url, dict(self.headers)))
            return Response(url=url, json_content=profile, headers={"content-type": "application/json"})

    instances = []

    def factory(*args, **kwargs):
        instance = RecordingAsyncClient()
        instances.append(instance)
        return instance

    return factory, instances


async def test_discovery_document_is_static_and_has_expected_endpoints():
    sso = AnyOAuthSSO("client_id", "client_secret")

    assert await sso.get_discovery_document() == {
        "authorization_endpoint": "https://api.anyoauth.com/authorize",
        "token_endpoint": "https://api.anyoauth.com/v1/token",
        "userinfo_endpoint": "https://api.anyoauth.com/v1/profile",
    }
    assert await sso.authorization_endpoint == "https://api.anyoauth.com/authorize"
    assert await sso.token_endpoint == "https://api.anyoauth.com/v1/token"
    assert await sso.userinfo_endpoint == "https://api.anyoauth.com/v1/profile"
    assert sso.provider == "anyoauth"


async def test_login_redirect_contains_provider_state_and_pkce_challenge():
    sso = AnyOAuthSSO(
        "client_id",
        "client_secret",
        redirect_uri="https://app.example/auth/callback",
    )
    async with sso:
        redirect = await sso.get_login_redirect()

    assert isinstance(redirect, RedirectResponse)
    assert redirect.status_code == 303
    location = urlsplit(redirect.headers["location"])
    query = parse_qs(location.query)

    assert f"{location.scheme}://{location.netloc}{location.path}" == "https://api.anyoauth.com/authorize"
    assert query["response_type"] == ["code"]
    assert query["client_id"] == ["client_id"]
    assert query["redirect_uri"] == ["https://app.example/auth/callback"]
    assert query["provider"] == ["google"]
    assert query["code_challenge_method"] == ["S256"]
    assert len(query["code_challenge"][0]) == 43
    assert query["state"][0] == cookie_value(redirect, sso.state_cookie_name)

    verifier = cookie_value(redirect, sso.pkce_cookie_name)
    expected_challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("utf-8")).digest()).decode("utf-8").rstrip("=")
    )
    assert query["code_challenge"] == [expected_challenge]
    assert query["state"][0] == sso._generated_state


@pytest.mark.parametrize(
    ("upstream_provider", "params", "expected"),
    [
        pytest.param("google", None, ["google"], id="default-google"),
        pytest.param("github", None, ["github"], id="constructor-github"),
        pytest.param("github", {"provider": "email"}, ["email"], id="request-email"),
        pytest.param(None, None, None, id="project-default"),
    ],
)
async def test_login_redirect_upstream_provider(
    upstream_provider: str | None, params: dict | None, expected: list[str] | None
):
    sso = AnyOAuthSSO(
        "client_id",
        "client_secret",
        redirect_uri="https://app.example/auth/callback",
        upstream_provider=upstream_provider,
    )
    async with sso:
        redirect = await sso.get_login_redirect(params=params)

    query = parse_qs(urlsplit(redirect.headers["location"]).query)
    assert query.get("provider") == expected


async def test_callback_sends_pkce_verifier_and_maps_profile(monkeypatch: pytest.MonkeyPatch):
    profile = {
        "subject": "usr_123",
        "provider": "google",
        "providerSubject": "google-subject",
        "name": "Jane Doe",
        "username": "jane",
        "email": "jane@example.com",
        "emailVerified": True,
        "avatarUrl": "https://avatars.example/jane.png",
    }
    token_response = {
        "access_token": "aop_test_token",
        "token_type": "Bearer",
        "expires_in": 900,
        "scope": "profile",
    }
    factory, instances = make_recording_client(profile, token_response)
    monkeypatch.setattr("httpx.AsyncClient", factory)

    login_sso = AnyOAuthSSO(
        "client_id",
        "client_secret",
        redirect_uri="https://app.example/auth/callback",
    )
    async with login_sso:
        redirect = await login_sso.get_login_redirect()
        query = parse_qs(urlsplit(redirect.headers["location"]).query)
        state = query["state"][0]
        verifier = cookie_value(redirect, login_sso.pkce_cookie_name)

    callback_sso = AnyOAuthSSO(
        "client_id",
        "client_secret",
        redirect_uri="https://app.example/auth/callback",
    )
    async with callback_sso:
        request = Request(
            url=f"https://app.example/auth/callback?code=auth-code&state={state}",
            query_params={"code": "auth-code", "state": state},
            cookies={callback_sso.state_cookie_name: state, callback_sso.pkce_cookie_name: verifier},
        )
        user = await callback_sso.verify_and_process(request)

    assert user == OpenID(
        id="usr_123",
        email="jane@example.com",
        email_verified=True,
        provider="anyoauth",
        display_name="Jane Doe",
        picture="https://avatars.example/jane.png",
    )

    assert len(instances) == 1
    client = instances[0]
    assert len(client.posts) == 1
    request_url, token_kwargs = client.posts[0]
    assert request_url == "https://api.anyoauth.com/v1/token"
    assert "auth" not in token_kwargs
    assert token_kwargs["headers"]["Content-Type"] == "application/x-www-form-urlencoded"
    body = parse_qs(token_kwargs["content"])
    assert body == {
        "grant_type": ["authorization_code"],
        "client_id": ["client_id"],
        "client_secret": ["client_secret"],
        "code": ["auth-code"],
        "redirect_uri": ["https://app.example/auth/callback"],
        "code_verifier": [verifier],
    }

    assert len(client.gets) == 1
    profile_url, profile_headers = client.gets[0]
    assert profile_url == "https://api.anyoauth.com/v1/profile"
    assert profile_headers["Authorization"] == "Bearer aop_test_token"
    assert profile_headers["Accept"] == "application/json"


@pytest.mark.parametrize(
    ("response", "expected"),
    [
        pytest.param(
            {
                "subject": "usr_1",
                "name": None,
                "username": "jane",
                "email": "jane@example.com",
                "emailVerified": True,
                "avatarUrl": None,
            },
            OpenID(
                id="usr_1",
                email="jane@example.com",
                email_verified=True,
                provider="anyoauth",
                display_name="jane",
            ),
            id="username-fallback",
        ),
        pytest.param(
            {"subject": "usr_2", "email": "jane@example.com", "emailVerified": False},
            OpenID(id="usr_2", email="jane@example.com", email_verified=False, provider="anyoauth"),
            id="unverified-email",
        ),
        pytest.param(
            {"subject": "usr_3", "email": None, "emailVerified": False},
            OpenID(id="usr_3", email=None, email_verified=False, provider="anyoauth"),
            id="missing-email",
        ),
        pytest.param(
            {"subject": "usr_4", "email": "", "username": None},
            OpenID(id="usr_4", email=None, email_verified=False, provider="anyoauth"),
            id="empty-email",
        ),
    ],
)
async def test_openid_from_response_mapping(response: dict, expected: OpenID):
    sso = AnyOAuthSSO("client_id", "client_secret")
    assert await sso.openid_from_response(response) == expected


@pytest.mark.parametrize(
    "response",
    [
        pytest.param({}, id="missing-subject"),
        pytest.param({"subject": ""}, id="empty-subject"),
        pytest.param({"subject": "   "}, id="blank-subject"),
        pytest.param({"subject": None}, id="null-subject"),
        pytest.param({"subject": 123}, id="non-string-subject"),
    ],
)
async def test_openid_from_response_rejects_missing_or_blank_subject(response: dict):
    sso = AnyOAuthSSO("client_id", "client_secret")
    with pytest.raises(SSOLoginError) as error:
        await sso.openid_from_response(response)
    assert error.value.status_code == 401


async def test_missing_redirect_uri_raises_value_error():
    sso = AnyOAuthSSO("client_id", "client_secret")
    async with sso:
        with pytest.raises(ValueError, match="redirect_uri must be provided"):
            await sso.get_login_url()
        with pytest.raises(ValueError, match="redirect_uri must be provided"):
            await sso.get_login_redirect()
