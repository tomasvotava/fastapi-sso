# FastAPI SSO

![Supported Python Versions](https://img.shields.io/pypi/pyversions/fastapi-sso)
[![Test coverage](https://codecov.io/gh/tomasvotava/fastapi-sso/graph/badge.svg?token=SIFCTVSSOS)](https://codecov.io/gh/tomasvotava/fastapi-sso)
![Tests Workflow Status](https://img.shields.io/github/actions/workflow/status/tomasvotava/fastapi-sso/test.yml?label=tests)
![Lint Workflow Status](https://img.shields.io/github/actions/workflow/status/tomasvotava/fastapi-sso/lint.yml?label=ruff)
![Mypy Workflow Status](https://img.shields.io/github/actions/workflow/status/tomasvotava/fastapi-sso/lint.yml?label=mypy)
![Black Workflow Status](https://img.shields.io/github/actions/workflow/status/tomasvotava/fastapi-sso/lint.yml?label=black)
![CodeQL Workflow Status](https://img.shields.io/github/actions/workflow/status/tomasvotava/fastapi-sso/codeql-analysis.yml?label=CodeQL)
![PyPi weekly downloads](https://img.shields.io/pypi/dw/fastapi-sso)
![Project License](https://img.shields.io/github/license/tomasvotava/fastapi-sso)
![PyPi Version](https://img.shields.io/pypi/v/fastapi-sso)

FastAPI plugin to enable SSO to most common providers (such as Facebook login, Google login and login via
Microsoft Office 365 account).

This allows you to implement the famous `Login with Google/Facebook/Microsoft` buttons functionality on your
backend very easily.

**Documentation**: [https://tomasvotava.github.io/fastapi-sso/](https://tomasvotava.github.io/fastapi-sso/)

**Source Code**: [https://github.com/tomasvotava/fastapi-sso](https://github.com/tomasvotava/fastapi-sso/)

## Demo site

An awesome demo site was created and is maintained by even awesomer
[Chris Karvouniaris (@chrisK824)](https://github.com/chrisK824). Chris has also posted multiple
Medium articles about FastAPI and FastAPI SSO.

Be sure to see his tutorials, follow him and show him some appreciation!

Please see his [announcement](https://github.com/tomasvotava/fastapi-sso/discussions/150) with all the links.

Quick links for the eager ones:

- [Demo site](https://fastapi-sso-example.vercel.app/)
- [Medium articles](https://medium.com/@christos.karvouniaris247)

## Security Notice

### Version `0.26.0` Update: Login Cookies Renamed

The `state` cookie could be set by any other subdomain of your site, which allowed login CSRF despite `state`
validation. It is now called `__Host-sso_state`, and browsers only accept that name from your app's own host.

**This is a breaking change** if you set or read the `sso_state` cookie yourself: use `sso.state_cookie_name`, and set
the cookie with `Secure`, `Path=/` and no `Domain`. Logins in progress during the upgrade have to be repeated.
In tests, fake requests need Starlette `Headers` with a `cookie` header, `request.cookies` is no longer read.

The PKCE cookie follows the same rules (`sso.pkce_cookie_name`) and is no longer readable by JavaScript.

A failed userinfo request now raises `SSOLoginError` instead of returning an empty user.

You are not protected if you use:

- `allow_insecure_http=True`. The cookies keep their old names, because browsers require HTTPS for the new ones. Don't use
  it in production, not even behind a proxy that handles HTTPS.
- `requires_state = False`. Callbacks without `state` are accepted.

### Version `0.22.0` Update: OAuth `state` Validation Is Now Enabled By Default

The `state` validation added in `0.19.0` was gated behind `SSOBase.requires_state`, which defaulted to `False`.
Applications that did not opt in performed no CSRF validation on the OAuth callback and remained vulnerable to
login CSRF. This was reported by [@mohammedix88](https://github.com/mohammedix88) (cystack.ps redteam)
in [GHSA-wgrh-7h2j-rg46](https://github.com/tomasvotava/fastapi-sso/security/advisories/GHSA-wgrh-7h2j-rg46).

Since `0.22.0`, `requires_state` defaults to `True` and a `state` received in the callback is always matched against
the `state` cookie set at login time.

**This is a breaking change.** A login flow that does not carry the `state` cookie back to the callback now fails
with `401 State cookie not found`. Two cases are affected:

- The SSO instance is not used as a context manager (`async with sso:`), so no state is generated. This usage already
  emitted a `SecurityWarning` and is now rejected at the callback.
- The login and callback endpoints are served from different hosts, so the browser does not return the cookie.
- The redirect response is built by hand from `get_login_url`, which returns a URL and sets no cookie. This case now
  emits a `SecurityWarning` at login time naming the callback error it will cause. Either switch to
  `get_login_redirect`, or set the `sso.state_cookie_name` cookie on your own response.

If you cannot carry the cookie across your deployment, you can opt out per instance, at the cost of losing CSRF
protection:

```python
sso = GoogleSSO(client_id, client_secret, redirect_uri)
sso.requires_state = False
```

### Version `0.19.0` Update: OAuth `state` Validation Fix

A critical OAuth login CSRF vulnerability caused by missing `state` validation was
reported by [@davidbors-snyk](https://github.com/davidbors-snyk) (Snyk Security Labs)
in [#266](https://github.com/tomasvotava/fastapi-sso/issues/266) and has been resolved
in version `0.19.0`.

Starting with `fastapi-sso==1.0.0`, OAuth `state` will be backed by a pluggable server-side store
(in-memory by default, with support for external stores such as `Redis`).

### Version `0.16.0` Update: Race Condition Bug Fix & Context Manager Change

A race condition bug in the login flow that could, in rare cases, allow one user
to assume the identity of another due to concurrent login requests was recently discovered
by [@parikls](https://github.com/parikls).
This issue was reported in [#186](https://github.com/tomasvotava/fastapi-sso/issues/186) and has been resolved
in version `0.16.0`.

**Details of the Fix:**

The bug was mitigated by introducing an async lock mechanism that ensures only one user can attempt the login
process at any given time. This prevents race conditions that could lead to unintended user identity crossover.

**Important Change:**

To fully support this fix, **users must now use the SSO instance within an `async with`
context manager**. This adjustment is necessary for proper handling of asynchronous operations.

The synchronous `with` context manager is now deprecated and will produce a warning.
It will be removed in future versions to ensure best practices for async handling.

**Impact:**

This bug could potentially affect deployments with high concurrency or scenarios where multiple users initiate
login requests simultaneously. To prevent potential issues and deprecation warnings, **update to
version `0.16.0` or later and modify your code to use the async with context**.

Code Example Update:

```python
# Before (deprecated)
with sso:
    openid = await sso.verify_and_process(request)

# After (recommended)
async with sso:
    openid = await sso.verify_and_process(request)
```

Thanks to both [@parikls](https://github.com/parikls) and the community for helping me identify and improve the
security of `fastapi-sso`. If you encounter any issues or potential vulnerabilities, please report them
immediately so they can be addressed.

For more details, refer to Issue [#186](https://github.com/tomasvotava/fastapi-sso/issues/186)
and PR [#189](https://github.com/tomasvotava/fastapi-sso/pull/189).

## Support this project

If you'd like to support this project, consider [buying me a coffee ☕](https://www.buymeacoffee.com/tomas.votava).
I tend to process Pull Requests faster when properly caffeinated 😉.

<a href="https://www.buymeacoffee.com/tomas.votava" target="_blank">
<img src="https://cdn.buymeacoffee.com/buttons/v2/default-yellow.png"
    alt="Buy Me A Coffee" style="height: 60px !important;width: 217px !important;" ></a>

## Supported login providers

### Official

- Google
- Microsoft
- Facebook
- Spotify
- Fitbit
- Github (credits to [Brandl](https://github.com/Brandl) for hint using `accept` header)
- generic (see [docs](https://tomasvotava.github.io/fastapi-sso/reference/sso.generic/))
- Notion
- Twitter (X)

### Contributed

- Kakao (by Jae-Baek Song - [thdwoqor](https://github.com/thdwoqor))
- Naver (by 1tang2bang92) - [1tang2bang92](https://github.com/1tang2bang92)
- Gitlab (by Alessandro Pischedda) - [Cereal84](https://github.com/Cereal84)
- Line (by Jimmy Yeh) - [jimmyyyeh](https://github.com/jimmyyyeh)
- LinkedIn (by Alessandro Pischedda) - [Cereal84](https://github.com/Cereal84)
- Yandex (by Akim Faskhutdinov) – [akimrx](https://github.com/akimrx)
- Seznam (by Tomas Koutek) - [TomasKoutek](https://github.com/TomasKoutek)
- Discord (by Kaelian Baudelet) - [afi-dev](https://github.com/afi-dev)
- Bitbucket (by Kaelian Baudelet) - [afi-dev](https://github.com/afi-dev)
- Soundcloud (by John) - [john-9474](https://github.com/john-9474)
- Apple (by John) - [john-9474](https://github.com/john-9474)
- Tidal (by John) - [john-9474](https://github.com/john-9474)
- AnyOAuth (by [bucabay](https://github.com/bucabay)) - Google, GitHub and passwordless email through one OAuth 2.0 broker

See [Contributing](#contributing) for a guide on how to contribute your own login provider.

## Installation

### Install using `pip`

```console
pip install fastapi-sso
```

### Install using `poetry`

```console
poetry add fastapi-sso
```

## Contributing

If you'd like to contribute and add your specific login provider, please see
[Contributing](https://tomasvotava.github.io/fastapi-sso/contributing) file.
