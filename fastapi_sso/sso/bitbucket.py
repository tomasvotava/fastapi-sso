"""BitBucket SSO Oauth Helper class"""

from typing import TYPE_CHECKING, ClassVar, Optional

import pydantic

from fastapi_sso.sso.base import DiscoveryDocument, OpenID, SSOBase

if TYPE_CHECKING:
    import httpx  # pragma: no cover


class BitbucketSSO(SSOBase):
    """Class providing login using BitBucket OAuth"""

    provider = "bitbucket"
    scope: ClassVar = ["account", "email"]
    version = "2.0"

    def __init__(
        self,
        client_id: str,
        client_secret: str,
        redirect_uri: pydantic.AnyHttpUrl | str | None = None,
        allow_insecure_http: bool = False,
        scope: list[str] | None = None,
    ):
        super().__init__(
            client_id=client_id,
            client_secret=client_secret,
            redirect_uri=redirect_uri,
            allow_insecure_http=allow_insecure_http,
            scope=scope,
        )

    async def get_useremail(self, session: Optional["httpx.AsyncClient"] = None) -> dict:
        """Get the response of the emails endpoint, empty if the request fails."""
        if session is None:
            raise ValueError("Session is required to make HTTP requests")

        response = await session.get(f"https://api.bitbucket.org/{self.version}/user/emails")
        if response.status_code != 200:
            return {}
        return response.json()

    async def get_discovery_document(self) -> DiscoveryDocument:
        return {
            "authorization_endpoint": "https://bitbucket.org/site/oauth2/authorize",
            "token_endpoint": "https://bitbucket.org/site/oauth2/access_token",
            "userinfo_endpoint": f"https://api.bitbucket.org/{self.version}/user",
        }

    async def openid_from_response(self, response: dict, session: Optional["httpx.AsyncClient"] = None) -> OpenID:
        emails = (await self.get_useremail(session=session)).get("values", [])
        # Bitbucket also lists addresses the user has not proven to own.
        confirmed = [item for item in emails if item.get("is_confirmed") is True]
        email = next((item for item in confirmed if item.get("is_primary") is True), next(iter(confirmed), None))
        uuid = response.get("uuid")
        return OpenID(
            email=email["email"] if email else None,
            email_verified=True if email else None,
            display_name=response.get("display_name"),
            provider=self.provider,
            id=uuid.strip("{}") if uuid else None,
            first_name=response.get("nickname"),
            picture=response.get("links", {}).get("avatar", {}).get("href"),
        )
