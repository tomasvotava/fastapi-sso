"""SSO login base dependency."""

import asyncio
import json
import logging
import os
import secrets
import warnings
from collections.abc import Callable
from types import TracebackType
from typing import Any, ClassVar, Literal, NotRequired, ParamSpec, TypedDict, TypeVar, overload
from urllib.parse import parse_qs, urlsplit

import httpx
import jwt
import pydantic
from oauthlib.oauth2 import WebApplicationClient
from starlette.exceptions import HTTPException
from starlette.requests import Request, cookie_parser
from starlette.responses import RedirectResponse

from fastapi_sso.pkce import get_pkce_challenge_pair
from fastapi_sso.state import generate_random_state

logger = logging.getLogger(__name__)

T = TypeVar("T")
P = ParamSpec("P")


def _decode_id_token(id_token: str, verify: bool = False) -> dict:
    return jwt.decode(id_token, options={"verify_signature": verify})


def _is_signed_jwt(token: str) -> bool:
    """Return whether the given body has the compact JWS serialization."""
    try:
        jwt.get_unverified_header(token)
    except jwt.PyJWTError:
        return False
    return True


def _media_type(response: httpx.Response) -> str:
    """Return the lowercased media type of a response, without its parameters.

    ``Content-Type: application/json; charset=utf-8`` yields ``application/json``.
    """
    return response.headers.get("content-type", "").partition(";")[0].strip().lower()


def _read_cookie(request: Request, name: str) -> str | None:
    """Return the value of the cookie called exactly `name`."""
    # `request.cookies` strips Unicode whitespace from names. A sibling domain can set `\xa0__Host-name`, which
    # browsers don't treat as `__Host-` prefixed, and it would be read as `__Host-name`.
    value = None
    for header in request.headers.getlist("cookie"):
        for pair in header.split(";"):
            key, separator, _ = pair.partition("=")
            if separator and key.strip(" \t") == name:
                value = cookie_parser(pair)[name]
    return value


class DiscoveryDocument(TypedDict):
    """Discovery document."""

    authorization_endpoint: str
    token_endpoint: str
    userinfo_endpoint: str
    jwks_uri: NotRequired[str]


class UnsetStateWarning(UserWarning):
    """Warning about unset state parameter."""


class ReusedOauthClientWarning(UserWarning):
    """Warning about reused oauth client instance."""


class SSOLoginError(HTTPException):
    """Raised when any login-related error ocurrs.

    Such as when user is not verified or if there was an attempt for fake login.
    """


class OpenID(pydantic.BaseModel):
    """Class (schema) to represent information got from sso provider in a common form."""

    id: str | None = None
    email: pydantic.EmailStr | None = None
    """Not necessarily verified, see `email_verified`."""
    email_verified: bool | None = None
    """Whether the provider reports `email` as verified. `None` if unknown."""
    first_name: str | None = None
    last_name: str | None = None
    display_name: str | None = None
    picture: str | None = None
    provider: str | None = None


class SecurityWarning(UserWarning):
    """Raised when insecure usage is detected"""


def requires_async_context(func: Callable[P, T]) -> Callable[P, T]:
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> T:
        if not args or not isinstance(args[0], SSOBase):
            return func(*args, **kwargs)
        if not args[0]._in_stack:
            warnings.warn(
                "Please make sure you are using SSO provider in an async context (using 'async with provider:'). "
                "See https://github.com/tomasvotava/fastapi-sso/issues/186 for more information.",
                category=SecurityWarning,
                stacklevel=1,
            )
        return func(*args, **kwargs)

    return wrapper


class SSOBase:
    """Base class for all SSO providers."""

    provider: str = NotImplemented
    client_id: str = NotImplemented
    client_secret: str = NotImplemented
    redirect_uri: pydantic.AnyHttpUrl | str | None = NotImplemented
    scope: ClassVar[list[str]] = []
    additional_headers: ClassVar[dict[str, Any] | None] = None
    uses_pkce: bool = False
    requires_state: bool = True
    cookie_samesite: Literal["lax", "none"] = "lax"
    """`SameSite` of the login cookies. Use `none` if the provider calls back with a cross-site POST request.

    Always `lax` if `allow_insecure_http` is set, because browsers accept `none` only over HTTPS.
    """
    use_id_token_for_user_info: ClassVar[bool] = False
    use_basic_auth: ClassVar[bool] = True
    # Only asymmetric algorithms: the response is verified with a public key from the
    # provider JWKS, so a token signed with a shared secret can never be accepted.
    userinfo_signing_algorithms: ClassVar[list[str]] = [
        "RS256",
        "RS384",
        "RS512",
        "ES256",
        "ES384",
        "ES512",
        "PS256",
        "PS384",
        "PS512",
    ]

    _pkce_challenge_length: int = 96

    def __init__(
        self,
        client_id: str,
        client_secret: str,
        redirect_uri: pydantic.AnyHttpUrl | str | None = None,
        allow_insecure_http: bool = False,
        use_state: bool = False,
        scope: list[str] | None = None,
    ):
        """Base class (mixin) for all SSO providers."""
        self.client_id: str = client_id
        self.client_secret: str = client_secret
        self.redirect_uri: pydantic.AnyHttpUrl | str | None = redirect_uri
        self.allow_insecure_http: bool = allow_insecure_http
        self._login_lock = asyncio.Lock()
        self._in_stack = False
        self._oauth_client: WebApplicationClient | None = None
        self._generated_state: str | None = None
        self._binds_state_cookie = False

        if self.allow_insecure_http:
            logger.debug("Initializing %s with allow_insecure_http=True", self.__class__.__name__)
            os.environ["OAUTHLIB_INSECURE_TRANSPORT"] = "1"

        # TODO: Remove use_state argument and attribute
        if use_state:
            warnings.warn(
                (
                    "Argument 'use_state' of SSOBase's constructor is deprecated and will be removed in "
                    "future releases. Use 'state' argument of individual methods instead."
                ),
                DeprecationWarning,
            )
        self._scope = scope or self.scope
        self._refresh_token: str | None = None
        self._id_token: str | None = None
        self._state: str | None = None
        self._pkce_code_challenge: str | None = None
        self._pkce_code_verifier: str | None = None
        self._pkce_challenge_method = "S256"

    def _cookie_name(self, name: str) -> str:
        # Browsers accept the prefix only on Secure cookies without a Domain, so other subdomains can't set them.
        return name if self.allow_insecure_http else f"__Host-{name}"

    @property
    def state_cookie_name(self) -> str:
        """Name of the cookie `state` is matched against.

        It is `__Host-sso_state`, or `sso_state` if `allow_insecure_http` is set. The prefixed cookie has to be
        set with `Secure`, `Path=/` and no `Domain`, otherwise browsers reject it.
        """
        return self._cookie_name("sso_state")

    @property
    def pkce_cookie_name(self) -> str:
        """Name of the cookie that carries the PKCE code verifier. Works the same way as `state_cookie_name`."""
        return self._cookie_name("pkce_code_verifier")

    def _set_cookie(self, response: RedirectResponse, name: str, value: str) -> None:
        response.set_cookie(
            name,
            value,
            httponly=True,
            samesite="lax" if self.allow_insecure_http else self.cookie_samesite,
            secure=not self.allow_insecure_http,
        )

    @property
    def state(self) -> str | None:
        """Retrieves the state as it was returned from the server.

        Warning:
            This will emit a warning if the state is unset, implying either that
            the server didn't return a state or `verify_and_process` hasn't been
            called yet.

        Returns:
            Optional[str]: The state parameter returned from the server.
        """
        if self._state is None:
            warnings.warn(
                "'state' parameter is unset. This means the server either "
                "didn't return state (was this expected?) or 'verify_and_process' hasn't been called yet.",
                UnsetStateWarning,
            )
        return self._state

    @property
    @requires_async_context
    def oauth_client(self) -> WebApplicationClient:
        """Retrieves the OAuth Client to aid in generating requests and parsing responses.

        Raises:
            NotImplementedError: If the provider is not supported or `client_id` is not set.

        Returns:
            WebApplicationClient: OAuth client instance.
        """
        if self.client_id == NotImplemented:
            raise NotImplementedError(f"Provider {self.provider} not supported")  # pragma: no cover
        if self._oauth_client is None:
            self._oauth_client = WebApplicationClient(self.client_id)
        return self._oauth_client

    @property
    @requires_async_context
    def access_token(self) -> str | None:
        """Retrieves the access token from token endpoint.

        Returns:
            Optional[str]: The access token if available.
        """
        return self.oauth_client.access_token

    @property
    @requires_async_context
    def refresh_token(self) -> str | None:
        """Retrieves the refresh token if returned from provider.

        Returns:
            Optional[str]: The refresh token if available.
        """
        return self._refresh_token or self.oauth_client.refresh_token

    @property
    @requires_async_context
    def id_token(self) -> str | None:
        """Retrieves the id token if returned from provider.

        Returns:
            Optional[str]: The id token if available.
        """
        return self._id_token

    async def openid_from_response(self, response: dict, session: httpx.AsyncClient | None = None) -> OpenID:
        """Converts a response from the provider's user info endpoint to an OpenID object.

        Args:
            response (dict): The response from the user info endpoint.
            session (Optional[httpx.AsyncClient]): The HTTPX AsyncClient session.

        Raises:
            NotImplementedError: If the provider is not supported.

        Returns:
            OpenID: The user information in a standardized format.
        """
        raise NotImplementedError(f"Provider {self.provider} not supported")

    async def openid_from_token(self, id_token: dict, session: httpx.AsyncClient | None = None) -> OpenID:
        """Converts an ID token from the provider's token endpoint to an OpenID object.

        Args:
            id_token (dict): The id token data retrieved from the token endpoint.
            session: (Optional[httpx.AsyncClient]): The HTTPX AsyncClient session.

        Returns:
            OpenID: The user information in a standardized format.
        """
        raise NotImplementedError(f"Provider {self.provider} not supported")

    async def get_discovery_document(self) -> DiscoveryDocument:
        """Retrieves the discovery document containing useful URLs.

        Raises:
            NotImplementedError: If the provider is not supported.

        Returns:
            DiscoveryDocument: A dictionary containing important endpoints like authorization, token and userinfo.
        """
        raise NotImplementedError(f"Provider {self.provider} not supported")

    @property
    async def authorization_endpoint(self) -> str | None:
        """Return `authorization_endpoint` from discovery document."""
        discovery = await self.get_discovery_document()
        return discovery.get("authorization_endpoint")

    @property
    async def token_endpoint(self) -> str | None:
        """Return `token_endpoint` from discovery document."""
        discovery = await self.get_discovery_document()
        return discovery.get("token_endpoint")

    @property
    async def userinfo_endpoint(self) -> str | None:
        """Return `userinfo_endpoint` from discovery document."""
        discovery = await self.get_discovery_document()
        return discovery.get("userinfo_endpoint")

    @property
    async def jwks_uri(self) -> str | None:
        """Return `jwks_uri` from discovery document."""
        discovery = await self.get_discovery_document()
        return discovery.get("jwks_uri")

    async def _signing_keys(self, token: str, session: httpx.AsyncClient) -> list[jwt.PyJWK]:
        """Return the provider keys that may have signed a signed userinfo response.

        The `kid` header is optional, so when it is absent every key of the JWKS is a
        candidate and the caller tries them until one verifies the signature.
        """
        uri = await self.jwks_uri
        if uri is None:
            raise SSOLoginError(
                401, f"Provider {self.provider!r} exposes no jwks_uri to verify its signed userinfo response."
            )
        jwks = (await session.get(uri)).json()
        try:
            keys = [jwt.PyJWK(key) for key in jwks.get("keys", [])]
        except jwt.PyJWKError as exc:
            raise SSOLoginError(
                401,
                f"Invalid JWKS document for provider {self.provider!r}: {exc}. "
                "Verifying a signed userinfo response requires the 'crypto' extra of this package.",
            ) from exc
        if not keys:
            raise SSOLoginError(401, f"The JWKS of provider {self.provider!r} holds no key.")
        try:
            kid = jwt.get_unverified_header(token).get("kid")
        except jwt.PyJWTError as exc:
            raise SSOLoginError(
                401, f"Invalid signed userinfo response from provider {self.provider!r}: {exc}"
            ) from exc
        if kid is None:
            return keys
        matching = [key for key in keys if key.key_id == kid]
        if not matching:
            raise SSOLoginError(401, f"No key matching kid={kid!r} in the JWKS of provider {self.provider!r}.")
        return matching

    async def _verify_signed_userinfo(self, token: str, session: httpx.AsyncClient) -> dict[str, Any]:
        """Verify a signed userinfo response against the provider JWKS and return its claims."""
        keys = await self._signing_keys(token, session)
        failures: list[jwt.PyJWTError] = []
        for key in keys:
            try:
                return jwt.decode(
                    token,
                    key.key,
                    algorithms=self.userinfo_signing_algorithms,
                    audience=self.client_id,
                )
            except jwt.PyJWTError as exc:
                logger.debug(
                    "Key %r of provider %r did not verify the signed userinfo response: %s",
                    key.key_id,
                    self.provider,
                    exc,
                )
                failures.append(exc)
        last_failure = failures[-1]
        details = "; ".join(
            f"{key.key_id or '<no kid>'}: {failure}" for key, failure in zip(keys, failures, strict=True)
        )
        raise SSOLoginError(
            401, f"Invalid signed userinfo response from provider {self.provider!r}: {details}"
        ) from last_failure

    async def parse_userinfo_response(self, response: httpx.Response, session: httpx.AsyncClient) -> dict[str, Any]:
        """Return the claims carried by a UserInfo endpoint response.

        OpenID Connect Core 1.0 (section 5.3.2) allows the provider to sign its
        UserInfo response: the claims are then returned as a JWT with an
        ``application/jwt`` content type, and the signature must be verified
        against the provider JWKS before the claims are trusted.

        Args:
            response (httpx.Response): The response of the UserInfo endpoint.
            session (httpx.AsyncClient): Client used to fetch the provider JWKS.

        Returns:
            dict[str, Any]: The claims carried by the response.

        Raises:
            SSOLoginError: If a signed response cannot be verified.
        """
        content_type = _media_type(response)
        match content_type:
            case "application/jwt":
                return await self._verify_signed_userinfo(response.text.strip(), session)
            case "application/json" | "text/json":
                return response.json()
            case _ if content_type.endswith("+json"):
                # RFC 6839 structured syntax suffix, e.g. application/merge-patch+json.
                return response.json()
            case _:
                # Providers do not always set an accurate content type, so fall back
                # to the body itself: a signed response uses the compact JWS
                # serialization, anything else is parsed as JSON.
                body = response.text.strip()
                if _is_signed_jwt(body):
                    return await self._verify_signed_userinfo(body, session)
                return response.json()

    async def get_login_url(
        self,
        *,
        redirect_uri: pydantic.AnyHttpUrl | str | None = None,
        params: dict[str, Any] | None = None,
        state: str | None = None,
    ) -> str:
        """Generates and returns the prepared login URL.

        Args:
            redirect_uri (Optional[str]): Overrides the `redirect_uri` specified on this instance.
            params (Optional[dict[str, Any]]): Additional query parameters to add to the login request.
            state (Optional[str]): The state parameter for the OAuth 2.0 authorization request.

        Raises:
            ValueError: If `redirect_uri` is not provided either at construction or request time.

        Returns:
            str: The prepared login URL.
        """
        params = params or {}
        redirect_uri = redirect_uri or self.redirect_uri
        if redirect_uri is None:
            raise ValueError("redirect_uri must be provided, either at construction or request time")
        if self.uses_pkce and not all((self._pkce_code_verifier, self._pkce_code_challenge)):
            warnings.warn(
                f"{self.__class__.__name__!r} uses PKCE and no code was generated yet. "
                "Use SSO class as a context manager to get rid of this warning and possible errors."
            )
        if self.requires_state and not state:
            if self._generated_state is None:
                warnings.warn(
                    f"{self.__class__.__name__!r} requires state in the request but none was provided nor "
                    "generated automatically. Use SSO as a context manager. The login process will most probably fail."
                )
            state = self._generated_state
        if state is not None and not self._binds_state_cookie:
            warnings.warn(
                f"'get_login_url' returns a URL only, so the 'state' it carries is not bound to the "
                f"'{self.state_cookie_name}' cookie and 'verify_and_process' will reject the callback with 'State "
                "cookie not found'. Use 'get_login_redirect', which sets the cookie, or set the cookie named by "
                "'state_cookie_name' on the response yourself.",
                category=SecurityWarning,
                stacklevel=2,
            )
        request_uri = self.oauth_client.prepare_request_uri(
            await self.authorization_endpoint,
            redirect_uri=redirect_uri,
            state=state,
            scope=self._scope,
            code_challenge=self._pkce_code_challenge,
            code_challenge_method=self._pkce_challenge_method,
            **params,
        )
        return request_uri

    async def get_login_redirect(
        self,
        *,
        redirect_uri: str | None = None,
        params: dict[str, Any] | None = None,
        state: str | None = None,
    ) -> RedirectResponse:
        """Constructs and returns a redirect response to the login page of OAuth SSO provider.

        Args:
            redirect_uri (Optional[str]): Overrides the `redirect_uri` specified on this instance.
            params (Optional[dict[str, Any]]): Additional query parameters to add to the login request.
            state (Optional[str]): The state parameter for the OAuth 2.0 authorization request.

        Returns:
            RedirectResponse: A Starlette response directing to the login page of the OAuth SSO provider.
        """
        if self.requires_state and not state:
            state = self._generated_state
        self._binds_state_cookie = True
        try:
            login_uri = await self.get_login_url(redirect_uri=redirect_uri, params=params, state=state)
        finally:
            self._binds_state_cookie = False
        response = RedirectResponse(login_uri, 303)
        if self.uses_pkce:
            self._set_cookie(response, self.pkce_cookie_name, str(self._pkce_code_verifier))
        if state is not None:
            self._set_cookie(response, self.state_cookie_name, state)
        return response

    @overload
    async def verify_and_process(
        self,
        request: Request,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, Any] | None = None,
        redirect_uri: str | None = None,
        convert_response: Literal[True] = True,
    ) -> OpenID | None: ...

    @overload
    async def verify_and_process(
        self,
        request: Request,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, Any] | None = None,
        redirect_uri: str | None = None,
        convert_response: Literal[False],
    ) -> dict[str, Any] | None: ...

    @requires_async_context
    async def verify_and_process(
        self,
        request: Request,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, Any] | None = None,
        redirect_uri: str | None = None,
        convert_response: Literal[True] | Literal[False] = True,
    ) -> OpenID | None | dict[str, Any] | None:
        """Processes the login given a FastAPI (Starlette) Request object. This should be used for the /callback path.

        Args:
            request (Request): FastAPI or Starlette request object.
            params (Optional[dict[str, Any]]): Additional query parameters to pass to the provider.
            headers (Optional[dict[str, Any]]): Additional headers to pass to the provider.
            redirect_uri (Optional[str]): Overrides the `redirect_uri` specified on this instance.
            convert_response (bool): If True, userinfo response is converted to OpenID object.

        Raises:
            SSOLoginError: If the 'code' parameter is not found in the callback request.

        Returns:
            Optional[OpenID]: User information as OpenID instance (if convert_response == True)
            Optional[dict[str, Any]]: The original JSON response from the API.
        """
        headers = headers or {}
        callback_params: dict[str, Any] = dict(request.query_params)

        request_method = str(getattr(request, "method", "GET")).upper()
        if "code" not in callback_params and request_method == "POST" and hasattr(request, "form"):
            callback_params = dict(await request.form())

        code = callback_params.get("code")
        if code is None:
            param_count = len(callback_params)
            has_state_param = "state" in callback_params
            logger.debug(
                "Callback request missing code parameter (param_count=%d, has_state_param=%s).",
                param_count,
                has_state_param,
            )
            raise SSOLoginError(400, "'code' parameter was not found in callback request")
        self._state = callback_params.get("state")
        if self._state is None and self.requires_state:
            raise SSOLoginError(400, "'state' parameter was not found in callback request")
        if self._state is not None:
            sso_state = _read_cookie(request, self.state_cookie_name)
            if sso_state is None:
                raise SSOLoginError(401, "State cookie not found")
            if not secrets.compare_digest(sso_state.encode(), self._state.encode()):
                raise SSOLoginError(401, "Invalid state")
        pkce_code_verifier: str | None = None
        if self.uses_pkce:
            pkce_code_verifier = _read_cookie(request, self.pkce_cookie_name)
            if pkce_code_verifier is None:
                warnings.warn(
                    "PKCE code verifier was not found in the request Cookie. This will probably lead to a login error."
                )
        return await self.process_login(
            code,
            request,
            params=params,
            additional_headers=headers,
            redirect_uri=redirect_uri,
            pkce_code_verifier=pkce_code_verifier,
            convert_response=convert_response,
        )

    def __enter__(self) -> "SSOBase":
        warnings.warn(
            "SSO Providers are supposed to be used in async context, please change 'with provider' to "
            "'async with provider'. See https://github.com/tomasvotava/fastapi-sso/issues/186 for more information.",
            DeprecationWarning,
            stacklevel=1,
        )
        self._oauth_client = None
        self._refresh_token = None
        self._id_token = None
        self._state = None
        if self.requires_state:
            self._generated_state = generate_random_state()
        if self.uses_pkce:
            self._pkce_code_verifier, self._pkce_code_challenge = get_pkce_challenge_pair(self._pkce_challenge_length)
        return self

    async def __aenter__(self) -> "SSOBase":
        await self._login_lock.acquire()
        self._in_stack = True
        self._oauth_client = None
        self._refresh_token = None
        self._id_token = None
        self._state = None
        if self.requires_state:
            self._generated_state = generate_random_state()
        if self.uses_pkce:
            self._pkce_code_verifier, self._pkce_code_challenge = get_pkce_challenge_pair(self._pkce_challenge_length)
        return self

    async def __aexit__(
        self,
        _exc_type: type[BaseException] | None,
        _exc_val: BaseException | None,
        _exc_tb: TracebackType | None,
    ) -> None:
        self._in_stack = False
        self._login_lock.release()

    def __exit__(
        self,
        _exc_type: type[BaseException] | None,
        _exc_val: BaseException | None,
        _exc_tb: TracebackType | None,
    ) -> None:
        return None

    @property
    def _extra_query_params(self) -> dict:
        return {}

    @overload
    async def process_login(
        self,
        code: str,
        request: Request,
        *,
        params: dict[str, Any] | None = None,
        additional_headers: dict[str, Any] | None = None,
        redirect_uri: str | None = None,
        pkce_code_verifier: str | None = None,
        convert_response: Literal[True] = True,
    ) -> OpenID | None: ...

    @overload
    async def process_login(
        self,
        code: str,
        request: Request,
        *,
        params: dict[str, Any] | None = None,
        additional_headers: dict[str, Any] | None = None,
        redirect_uri: str | None = None,
        pkce_code_verifier: str | None = None,
        convert_response: Literal[False],
    ) -> dict[str, Any] | None: ...

    @requires_async_context
    async def process_login(
        self,
        code: str,
        request: Request,
        *,
        params: dict[str, Any] | None = None,
        additional_headers: dict[str, Any] | None = None,
        redirect_uri: str | None = None,
        pkce_code_verifier: str | None = None,
        convert_response: Literal[True] | Literal[False] = True,
    ) -> OpenID | None | dict[str, Any] | None:
        """Processes login from the callback endpoint to verify the user and request user info endpoint.
        It's a lower-level method, typically, you should use `verify_and_process` instead.

        Args:
            code (str): The authorization code.
            request (Request): FastAPI or Starlette request object.
            params (Optional[dict[str, Any]]): Additional query parameters to pass to the provider.
            additional_headers (Optional[dict[str, Any]]): Additional headers to be added to all requests.
            redirect_uri (Optional[str]): Overrides the `redirect_uri` specified on this instance.
            pkce_code_verifier (Optional[str]): A PKCE code verifier sent to the server to verify the login request.
            convert_response (bool): If True, userinfo response is converted to OpenID object.

        Raises:
            ReusedOauthClientWarning: If the SSO object is reused, which is not safe and caused security issues.
            SSOLoginError: If the userinfo request fails or a required ID token is missing.

        Returns:
            Optional[OpenID]: User information in OpenID format if the login was successful (convert_response == True).
            Optional[dict[str, Any]]: Original userinfo API endpoint response.
        """
        if self._oauth_client is not None:  # pragma: no cover
            self._oauth_client = None
            self._refresh_token = None
            self._id_token = None
            warnings.warn(
                (
                    "Reusing the SSO object is not safe and caused a security issue in previous versions."
                    "To make sure you don't see this warning, please use the SSO object as a context manager."
                ),
                ReusedOauthClientWarning,
            )
        params = params or {}
        params.update(self._extra_query_params)
        additional_headers = additional_headers or {}
        additional_headers.update(self.additional_headers or {})

        url = request.url

        if not self.allow_insecure_http and url.scheme != "https":
            current_url = str(url).replace("http://", "https://")
        else:
            current_url = str(url)

        current_path = f"{url.scheme}://{url.netloc}{url.path}"
        parsed_current_url = urlsplit(current_url)
        has_code_in_query = "code" in parse_qs(parsed_current_url.query)
        authorization_response: str | None = current_url if has_code_in_query else None

        if pkce_code_verifier:
            params.update({"code_verifier": pkce_code_verifier})

        token_url, headers, body = self.oauth_client.prepare_token_request(
            await self.token_endpoint,
            authorization_response=authorization_response,
            redirect_url=redirect_uri or self.redirect_uri or current_path,
            code=code,
            **params,
        )  # type: ignore

        if token_url is None:  # pragma: no cover
            return None

        headers.update(additional_headers)

        auth: httpx.BasicAuth | None = None
        if self.use_basic_auth:
            auth = httpx.BasicAuth(self.client_id, self.client_secret)

        async with httpx.AsyncClient() as session:
            if auth is None:
                response = await session.post(token_url, headers=headers, content=body)
            else:
                response = await session.post(token_url, headers=headers, content=body, auth=auth)
            content = response.json()
            self._refresh_token = content.get("refresh_token")
            self._id_token = content.get("id_token")
            self.oauth_client.parse_request_body_response(json.dumps(content))

            uri, headers, _ = self.oauth_client.add_token(await self.userinfo_endpoint)
            headers.update(additional_headers)
            session.headers.update(headers)
            if convert_response and self.use_id_token_for_user_info:
                if not self._id_token:
                    raise SSOLoginError(401, f"Provider {self.provider!r} did not return id token.")
                return await self.openid_from_token(_decode_id_token(self._id_token), session)
            response = await session.get(uri)
            if not response.is_success:
                raise SSOLoginError(
                    401, f"Userinfo request to provider {self.provider!r} failed with status {response.status_code}"
                )
            content = await self.parse_userinfo_response(response, session)
            if convert_response:
                return await self.openid_from_response(content, session)
            return content
