from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from fastapi_sso import (
    AppleSSO,
    BitbucketSSO,
    DiscordSSO,
    FacebookSSO,
    GithubSSO,
    GitlabSSO,
    GoogleSSO,
    LineSSO,
    LinkedInSSO,
    MicrosoftSSO,
    NaverSSO,
    NotionSSO,
    SpotifySSO,
    SSOBase,
    TidalSSO,
)
from fastapi_sso.sso.seznam import SeznamSSO
from fastapi_sso.sso.yandex import YandexSSO

EMAIL = "test@example.com"


def oidc_response(**flags: Any) -> dict[str, Any]:
    return {"sub": "test", "email": EMAIL, **flags}


def notion_response(**flags: Any) -> dict[str, Any]:
    user = {"id": "test", "name": "Test", "avatar_url": None, "person": {"email": EMAIL, **flags}}
    return {"bot": {"owner": {"type": "user", "user": user}}}


def tidal_response(**flags: Any) -> dict[str, Any]:
    return {"data": {"id": "test", "attributes": {"email": EMAIL, **flags}}}


def session_returning(content: Any) -> MagicMock:
    return MagicMock(get=AsyncMock(return_value=MagicMock(status_code=200, json=lambda: content)))


@pytest.mark.parametrize(
    ("provider_class", "response", "expected"),
    [
        (AppleSSO, oidc_response(email_verified=True), True),
        (AppleSSO, oidc_response(email_verified="true"), True),
        (AppleSSO, oidc_response(email_verified="false"), False),
        (AppleSSO, oidc_response(), None),
        (LinkedInSSO, oidc_response(email_verified=True), True),
        (LinkedInSSO, oidc_response(email_verified=False), False),
        (LinkedInSSO, oidc_response(), None),
        (NotionSSO, notion_response(email_verified=True), True),
        (NotionSSO, notion_response(email_verified=False), False),
        (NotionSSO, notion_response(), None),
        (TidalSSO, tidal_response(emailVerified=True), True),
        (TidalSSO, tidal_response(emailVerified=False), False),
        (TidalSSO, tidal_response(), None),
        (GoogleSSO, oidc_response(email_verified=True), True),
        (DiscordSSO, {"id": "test", "email": EMAIL, "verified": True}, True),
        (MicrosoftSSO, {"id": "test", "mail": EMAIL}, None),
        (SpotifySSO, {"id": "test", "email": EMAIL}, None),
        (FacebookSSO, {"id": "test", "email": EMAIL}, None),
        (LineSSO, oidc_response(), None),
        (NaverSSO, {"response": {"id": "test", "email": EMAIL}}, None),
        (SeznamSSO, {"oauth_user_id": "test", "email": EMAIL}, None),
        (YandexSSO, {"id": "test", "default_email": EMAIL}, None),
        (
            GitlabSSO,
            {"id": 1, "username": "test", "avatar_url": None, "email": EMAIL, "confirmed_at": "2012-05-23T09:05:22Z"},
            None,
        ),
    ],
)
async def test_reports_what_the_provider_said(
    provider_class: type[SSOBase], response: dict[str, Any], expected: bool | None
):
    openid = await provider_class("client_id", "client_secret").openid_from_response(response)
    assert openid.email == EMAIL
    assert openid.email_verified is expected


async def test_discord_unverified_email_has_no_flag():
    response = {"id": "test", "email": EMAIL, "verified": False}
    openid = await DiscordSSO("client_id", "client_secret").openid_from_response(response)
    assert openid.email is None
    assert openid.email_verified is None


@pytest.mark.parametrize(("confirmed", "expected"), [(True, True), (False, None)])
async def test_bitbucket(confirmed: bool, expected: bool | None):
    session = session_returning({"values": [{"email": EMAIL, "is_primary": True, "is_confirmed": confirmed}]})
    openid = await BitbucketSSO("client_id", "client_secret").openid_from_response({"uuid": "{test}"}, session)
    assert openid.email_verified is expected


@pytest.mark.parametrize(
    ("profile_email", "verified", "expected"),
    [
        pytest.param(None, True, True, id="verified-primary"),
        pytest.param(None, False, None, id="unverified-primary"),
        pytest.param(EMAIL, True, None, id="public-profile-email"),
    ],
)
async def test_github(profile_email: str | None, verified: bool, expected: bool | None):
    session = session_returning([{"email": EMAIL, "primary": True, "verified": verified}])
    response = {"id": 1, "login": "test", "avatar_url": None, "email": profile_email}
    openid = await GithubSSO("client_id", "client_secret").openid_from_response(response, session)
    assert openid.email_verified is expected
