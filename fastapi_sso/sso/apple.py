"""Apple SSO Login helper."""

from typing import TYPE_CHECKING, Any, ClassVar, Optional

import pydantic

from fastapi_sso.sso.base import DiscoveryDocument, OpenID, SSOBase

if TYPE_CHECKING:
    import httpx  # pragma: no cover


class AppleSSO(SSOBase):
    """Class providing login via Apple ID OAuth.

    Requires HTTPS. Don't set `allow_insecure_http`, not even behind a proxy that handles HTTPS: browsers wouldn't send
    the login cookies back, because Apple calls back with a cross-site POST request.

    Install `python-multipart`, Starlette needs it to read that request.
    """

    provider = "apple"
    scope: ClassVar = ["openid", "email"]
    use_id_token_for_user_info: ClassVar = True
    use_basic_auth: ClassVar = False
    cookie_samesite = "none"

    async def get_login_url(
        self,
        *,
        redirect_uri: pydantic.AnyHttpUrl | str | None = None,
        params: dict[str, Any] | None = None,
        state: str | None = None,
    ) -> str:
        """Generate Apple login URL with `form_post` callback mode.

        Apple requires `response_mode=form_post` when requesting `name` or `email`.
        """
        auth_params = {"response_mode": "form_post"}
        if params:
            auth_params.update(params)
        return await super().get_login_url(redirect_uri=redirect_uri, params=auth_params, state=state)

    @property
    def _extra_query_params(self) -> dict:
        return {"client_secret": self.client_secret}

    async def get_discovery_document(self) -> DiscoveryDocument:
        """Get document containing handy URLs."""
        return {
            "authorization_endpoint": "https://appleid.apple.com/auth/authorize",
            "token_endpoint": "https://appleid.apple.com/auth/token",
            "userinfo_endpoint": "https://appleid.apple.com/auth/keys",
        }

    async def openid_from_token(self, id_token: dict, session: Optional["httpx.AsyncClient"] = None) -> OpenID:
        return await self.openid_from_response(id_token, session)

    async def openid_from_response(self, response: dict, session: Optional["httpx.AsyncClient"] = None) -> OpenID:
        """Return OpenID from user information provided by Apple."""
        return OpenID(
            id=response.get("sub"),
            email=response.get("email"),
            email_verified=response.get("email_verified"),
            provider=self.provider,
        )
