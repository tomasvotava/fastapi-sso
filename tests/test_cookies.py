import pytest
from starlette.requests import Request
from starlette.responses import Response

from fastapi_sso import AppleSSO, GoogleSSO, SSOBase, TidalSSO, TwitterSSO


def set_cookie_headers(response: Response) -> dict[str, str]:
    return {header.partition("=")[0]: header for header in response.headers.getlist("set-cookie")}


@pytest.fixture
def sso() -> SSOBase:
    return TidalSSO("client_id", "client_secret", redirect_uri="https://localhost/callback")


@pytest.fixture
def insecure_sso(monkeypatch: pytest.MonkeyPatch) -> SSOBase:
    monkeypatch.setenv("OAUTHLIB_INSECURE_TRANSPORT", "1")
    return TidalSSO("client_id", "client_secret", redirect_uri="http://localhost/callback", allow_insecure_http=True)


async def test_cookies_are_hardened(sso: SSOBase):
    async with sso:
        cookies = set_cookie_headers(await sso.get_login_redirect())
    assert set(cookies) == {"__Host-pkce_code_verifier", "__Host-sso_state"}
    for cookie in cookies.values():
        assert cookie.endswith("; HttpOnly; Path=/; SameSite=lax; Secure")


async def test_insecure_http_uses_plain_cookies(insecure_sso: SSOBase):
    insecure_sso.cookie_samesite = "none"
    async with insecure_sso:
        cookies = set_cookie_headers(await insecure_sso.get_login_redirect())
    assert set(cookies) == {"pkce_code_verifier", "sso_state"}
    for cookie in cookies.values():
        assert cookie.endswith("; HttpOnly; Path=/; SameSite=lax")


async def test_samesite_can_be_overridden(sso: SSOBase):
    sso.cookie_samesite = "none"
    async with sso:
        cookies = set_cookie_headers(await sso.get_login_redirect())
    assert len(cookies) == 2
    for cookie in cookies.values():
        assert cookie.endswith("; SameSite=none; Secure")


async def test_no_pkce_cookie_without_pkce():
    sso = GoogleSSO("client_id", "client_secret", redirect_uri="https://localhost/callback")
    sso.get_discovery_document = TwitterSSO("client_id", "client_secret").get_discovery_document
    async with sso:
        assert set(set_cookie_headers(await sso.get_login_redirect())) == {"__Host-sso_state"}


@pytest.mark.parametrize("fixture", ["sso", "insecure_sso"])
async def test_code_verifier_round_trip(fixture: str, request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch):
    provider: SSOBase = request.getfixturevalue(fixture)

    async def fake_process_login(self, code, request, **kwargs):
        return kwargs["pkce_code_verifier"]

    monkeypatch.setattr(SSOBase, "process_login", fake_process_login)
    async with provider:
        response = await provider.get_login_redirect()
        verifier = provider._pkce_code_verifier
    cookies = "; ".join(header.partition(";")[0] for header in set_cookie_headers(response).values())
    callback = Request(
        {
            "type": "http",
            "method": "GET",
            "query_string": f"code=code&state={provider._generated_state}".encode(),
            "headers": [(b"cookie", cookies.encode())],
        }
    )
    async with provider:
        assert await provider.verify_and_process(callback) == verifier


@pytest.mark.parametrize("name", ["pkce_code_verifier", "\xa0__Host-pkce_code_verifier"])
async def test_forged_code_verifier_cookie_is_ignored(sso: SSOBase, monkeypatch: pytest.MonkeyPatch, name: str):
    async def fake_process_login(self, code, request, **kwargs):
        return kwargs["pkce_code_verifier"]

    monkeypatch.setattr(SSOBase, "process_login", fake_process_login)
    callback = Request(
        {
            "type": "http",
            "method": "GET",
            "query_string": b"code=code&state=state",
            "headers": [(b"cookie", f"__Host-sso_state=state; {name}=forged".encode("latin-1"))],
        }
    )
    async with sso:
        with pytest.warns(UserWarning, match="PKCE code verifier was not found"):
            assert await sso.verify_and_process(callback) is None


async def test_apple_state_survives_cross_site_post(monkeypatch: pytest.MonkeyPatch):
    async def fake_process_login(self, code, request, **kwargs):
        return "logged-in"

    monkeypatch.setattr(SSOBase, "process_login", fake_process_login)
    sso = AppleSSO("client_id", "client_secret", redirect_uri="https://localhost/callback")
    async with sso:
        cookie = set_cookie_headers(await sso.get_login_redirect())["__Host-sso_state"]
        assert cookie.endswith("; HttpOnly; Path=/; SameSite=none; Secure")

        body = f"code=code&state={sso._generated_state}".encode()

        async def receive():
            return {"type": "http.request", "body": body, "more_body": False}

        scope = {
            "type": "http",
            "method": "POST",
            "scheme": "https",
            "server": ("localhost", 443),
            "path": "/callback",
            "query_string": b"",
            "headers": [
                (b"cookie", cookie.partition(";")[0].encode()),
                (b"content-type", b"application/x-www-form-urlencoded"),
            ],
        }
        assert await sso.verify_and_process(Request(scope, receive)) == "logged-in"
