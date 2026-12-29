from typing import cast
from unittest.mock import AsyncMock, MagicMock

import jwt
import pytest
from starlette.datastructures import URL
from starlette.requests import Request
from utils import Response, cookie_headers, make_fake_async_client

from fastapi_sso import AppleSSO, BitbucketSSO, DiscordSSO, GithubSSO, NotionSSO, OpenID, SoundcloudSSO, SSOLoginError
from fastapi_sso.sso.base import SecurityWarning, SSOBase


async def test_notion_openid_response():
    sso = NotionSSO("client_id", "client_secret")
    valid_response = {
        "bot": {
            "owner": {
                "type": "user",
                "user": {
                    "id": "test",
                    "person": {"email": "test@example.com"},
                    "avatar_url": "avatar",
                    "name": "Test User",
                },
            }
        }
    }
    invalid_response = {"bot": {"owner": {"type": "workspace", "workspace": {}}}}
    with pytest.raises(SSOLoginError):
        await sso.openid_from_response(invalid_response)
    openid = OpenID(id="test", email="test@example.com", display_name="Test User", picture="avatar", provider="notion")
    assert await sso.openid_from_response(valid_response) == openid


async def test_bitbucket_openid_response():
    sso = BitbucketSSO("client_id", "client_secret")
    valid_response = {
        "uuid": "00000000-0000-0000-0000-000000000000",
        "nickname": "testuser",
        "links": {"avatar": {"href": "https://example.com/myavatar.png"}},
        "display_name": "Test User",
    }

    class FakeSesssion:
        async def get(self, url: str) -> MagicMock:
            response = MagicMock(status_code=200)
            response.json.return_value = {
                "values": [{"email": "test@example.com", "is_primary": True, "is_confirmed": True}]
            }
            return response

    openid = OpenID(
        id=valid_response["uuid"],
        display_name=valid_response["display_name"],
        provider="bitbucket",
        email="test@example.com",
        email_verified=True,
        first_name="testuser",
        picture=valid_response["links"]["avatar"]["href"],
    )

    with pytest.raises(ValueError, match="Session is required to make HTTP requests"):
        await sso.openid_from_response(valid_response)

    assert openid == await sso.openid_from_response(valid_response, FakeSesssion())


@pytest.mark.parametrize(
    ("emails", "expected"),
    [
        pytest.param(
            [
                {"email": "unconfirmed@example.com", "is_primary": False, "is_confirmed": False},
                {"email": "primary@example.com", "is_primary": True, "is_confirmed": True},
            ],
            "primary@example.com",
            id="unconfirmed-listed-first",
        ),
        pytest.param(
            [
                {"email": "secondary@example.com", "is_primary": False, "is_confirmed": True},
                {"email": "primary@example.com", "is_primary": True, "is_confirmed": True},
            ],
            "primary@example.com",
            id="primary-preferred",
        ),
        pytest.param(
            [
                {"email": "unconfirmed@example.com", "is_primary": True, "is_confirmed": False},
                {"email": "secondary@example.com", "is_primary": False, "is_confirmed": True},
            ],
            "secondary@example.com",
            id="unconfirmed-primary-skipped",
        ),
        pytest.param(
            [{"email": "unconfirmed@example.com", "is_primary": True, "is_confirmed": False}],
            None,
            id="only-unconfirmed",
        ),
        pytest.param([{"email": "unknown@example.com"}], None, id="flags-missing"),
        pytest.param([], None, id="no-emails"),
    ],
)
async def test_bitbucket_returns_only_confirmed_email(emails: list[dict], expected: str | None):
    session = MagicMock()
    session.get = AsyncMock(return_value=Response(url="", json_content={"values": emails}))
    openid = await BitbucketSSO("client_id", "client_secret").openid_from_response({"uuid": "{user-id}"}, session)
    assert openid.email == expected
    assert openid.id == "user-id"


@pytest.mark.parametrize("provider_class", [BitbucketSSO, SoundcloudSSO])
@pytest.mark.parametrize("response", [{}, {"id": None, "uuid": None}])
async def test_missing_user_id_is_none(provider_class: type[SSOBase], response: dict):
    session = MagicMock(get=AsyncMock(return_value=Response(json_content={"values": []})))
    openid = await provider_class("client_id", "client_secret").openid_from_response(response, session)
    assert openid.id is None


@pytest.mark.parametrize("flags", [{"verified": False}, {"verified": None}, {}])
async def test_discord_omits_unverified_email(flags: dict):
    openid = await DiscordSSO("client_id", "client_secret").openid_from_response(
        {"id": "user-id", "email": "unverified@example.com", **flags}
    )
    assert openid.email is None
    assert openid.id == "user-id"


@pytest.mark.parametrize(
    ("flags", "expected"),
    [
        ({"verified": True}, "primary@example.com"),
        ({"verified": False}, None),
        ({}, None),
    ],
)
async def test_github_returns_only_verified_primary_email(flags: dict, expected: str | None):
    emails = [
        {"email": "secondary@example.com", "primary": False, "verified": True},
        {"email": "primary@example.com", "primary": True, **flags},
    ]
    session = MagicMock()
    session.get = AsyncMock(return_value=MagicMock(status_code=200, json=lambda: emails))
    openid = await GithubSSO("client_id", "client_secret").openid_from_response(
        {"id": 1, "login": "user", "avatar_url": None, "email": None}, session
    )
    assert openid.email == expected
    assert openid.id == "1"


async def test_apple_login_url_uses_form_post():
    sso = AppleSSO("client_id", "client_secret", redirect_uri="https://localhost/auth/callback")
    async with sso:
        with pytest.warns(SecurityWarning, match="not bound to the '__Host-sso_state' cookie"):
            url = await sso.get_login_url()
    assert "response_mode=form_post" in url


async def test_apple_verify_and_process_form_post_callback(monkeypatch: pytest.MonkeyPatch):
    sso = AppleSSO("client_id", "client_secret", redirect_uri="https://localhost/auth/callback")
    fake_id_token = jwt.encode({"email": "user@idtoken.com"}, key="test", algorithm="HS256")
    fake_user_info = Response(url="https://localhost", json_content={"ok": True})
    FakeAsyncClient = make_fake_async_client(
        returns_post=Response(url="https://localhost", json_content={"access_token": "token", "id_token": fake_id_token}),
        returns_get=fake_user_info,
    )

    class PostRequest:
        method = "POST"
        query_params = {}
        headers = cookie_headers({sso.state_cookie_name: "state"})
        url = URL("https://localhost/auth/callback")

        @staticmethod
        async def form():
            return {"code": "code", "state": "state"}

    monkeypatch.setattr("httpx.AsyncClient", FakeAsyncClient)
    monkeypatch.setattr("jwt.decode", lambda _, options: {"sub": "apple-user-id", "email": "test@example.com"})

    async with sso:
        user = await sso.verify_and_process(cast(Request, PostRequest()))

    assert user is not None
    assert user.id == "apple-user-id"
    assert user.email == "test@example.com"
