"""AnyOAuth SSO Login Helper."""

from typing import TYPE_CHECKING, Any, ClassVar, Optional

import pydantic

from fastapi_sso.sso.base import DiscoveryDocument, OpenID, SSOBase, SSOLoginError

if TYPE_CHECKING:
    import httpx  # pragma: no cover


class AnyOAuthSSO(SSOBase):
    """Class providing login via AnyOAuth.

    AnyOAuth is an OAuth 2.0 broker for Google, GitHub and passwordless email. The application
    receives an AnyOAuth-issued profile token and keeps its own session; provider tokens never
    reach the application.

    `upstream_provider` selects the provider shown on the AnyOAuth sign-in page (`"google"` by
    default, `"github"` and `"email"` are also supported). Pass `None` to let the AnyOAuth
    project's default provider apply, or pass `params={"provider": "github"}` to `get_login_url`
    / `get_login_redirect` to override it for a single request.
    """

    provider = "anyoauth"
    scope: ClassVar = []
    uses_pkce = True
    use_basic_auth: ClassVar = False
    additional_headers: ClassVar = {"Accept": "application/json"}

    def __init__(
        self,
        client_id: str,
        client_secret: str,
        redirect_uri: pydantic.AnyHttpUrl | str | None = None,
        allow_insecure_http: bool = False,
        use_state: bool = False,
        scope: list[str] | None = None,
        upstream_provider: str | None = "google",
    ) -> None:
        super().__init__(
            client_id=client_id,
            client_secret=client_secret,
            redirect_uri=redirect_uri,
            allow_insecure_http=allow_insecure_http,
            use_state=use_state,
            scope=scope,
        )
        self.upstream_provider = upstream_provider

    @property
    def _extra_query_params(self) -> dict:
        return {"client_secret": self.client_secret}

    async def get_login_url(
        self,
        *,
        redirect_uri: pydantic.AnyHttpUrl | str | None = None,
        params: dict[str, Any] | None = None,
        state: str | None = None,
    ) -> str:
        """Generate the AnyOAuth authorization URL, including the upstream provider when set."""
        auth_params: dict[str, Any] = {}
        if self.upstream_provider:
            auth_params["provider"] = self.upstream_provider
        if params:
            auth_params.update(params)
        return await super().get_login_url(redirect_uri=redirect_uri, params=auth_params, state=state)

    @staticmethod
    async def get_discovery_document() -> DiscoveryDocument:
        """Return AnyOAuth's fixed endpoints without making a network request."""
        return {
            "authorization_endpoint": "https://api.anyoauth.com/authorize",
            "token_endpoint": "https://api.anyoauth.com/v1/token",
            "userinfo_endpoint": "https://api.anyoauth.com/v1/profile",
        }

    async def openid_from_response(self, response: dict, session: Optional["httpx.AsyncClient"] = None) -> OpenID:
        """Convert an AnyOAuth profile response to an OpenID object."""
        subject = response.get("subject")
        if not isinstance(subject, str) or not subject.strip():
            raise SSOLoginError(401, "AnyOAuth profile response is missing a subject")
        return OpenID(
            id=subject,
            email=response.get("email") or None,
            email_verified=bool(response.get("emailVerified")),
            provider=self.provider,
            display_name=response.get("name") or response.get("username") or None,
            picture=response.get("avatarUrl") or None,
        )
