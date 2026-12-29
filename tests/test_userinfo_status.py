from typing import Any
from unittest.mock import AsyncMock, MagicMock

import httpx
import jwt
import pytest
from utils import Request

from fastapi_sso import AppleSSO, BitbucketSSO, LinkedInSSO, OpenID, SpotifySSO, SSOBase, SSOLoginError

ID_TOKEN = jwt.encode({"sub": "test"}, key="0" * 32, algorithm="HS256")


class FakeProvider:
    """Token endpoint always succeeds, userinfo endpoint fails with `userinfo_status`."""

    def __init__(self) -> None:
        self.userinfo_status = 401
        self.userinfo_requests = 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(200, json={"access_token": "token", "token_type": "Bearer", "id_token": ID_TOKEN})
        self.userinfo_requests += 1
        return httpx.Response(self.userinfo_status, json={"error": "denied"})


class SessionInspectingSSO(LinkedInSSO):
    async def openid_from_token(self, id_token: dict, session: httpx.AsyncClient | None = None) -> OpenID:
        assert session is not None
        return OpenID(id=session.headers["Authorization"])


@pytest.fixture(autouse=True)
def fake_provider(monkeypatch: pytest.MonkeyPatch) -> FakeProvider:
    provider = FakeProvider()
    client = httpx.AsyncClient
    monkeypatch.setattr("httpx.AsyncClient", lambda: client(transport=httpx.MockTransport(provider)))
    return provider


async def process_login(provider_class: type[SSOBase], **kwargs: Any) -> OpenID | dict[str, Any] | None:
    async with provider_class("client_id", "client_secret") as sso:
        return await sso.process_login("code", Request(url="https://localhost?code=code"), **kwargs)


@pytest.mark.parametrize("status", [302, 401, 403, 500])
@pytest.mark.parametrize("convert_response", [True, False])
async def test_failed_userinfo_request_is_rejected(fake_provider: FakeProvider, status: int, convert_response: bool):
    fake_provider.userinfo_status = status
    with pytest.raises(SSOLoginError, match=f"'spotify' failed with status {status}") as error:
        await process_login(SpotifySSO, convert_response=convert_response)
    assert error.value.status_code == 401


@pytest.mark.parametrize("provider_class", [AppleSSO, LinkedInSSO])
async def test_id_token_login_does_not_request_userinfo(fake_provider: FakeProvider, provider_class: type[SSOBase]):
    openid = await process_login(provider_class)
    assert isinstance(openid, OpenID)
    assert openid.id == "test"
    assert fake_provider.userinfo_requests == 0


@pytest.mark.parametrize("provider_class", [AppleSSO, LinkedInSSO])
async def test_id_token_provider_rejects_failed_raw_userinfo(provider_class: type[SSOBase]):
    with pytest.raises(SSOLoginError, match="failed with status 401"):
        await process_login(provider_class, convert_response=False)


async def test_openid_from_token_gets_authorized_session():
    openid = await process_login(SessionInspectingSSO)
    assert isinstance(openid, OpenID)
    assert openid.id == "Bearer token"


async def test_bitbucket_failed_emails_request_yields_no_email():
    session = MagicMock(get=AsyncMock(return_value=httpx.Response(403, text="Forbidden")))
    openid = await BitbucketSSO("client_id", "client_secret").openid_from_response({"uuid": "{test}"}, session)
    assert openid.id == "test"
    assert openid.email is None
