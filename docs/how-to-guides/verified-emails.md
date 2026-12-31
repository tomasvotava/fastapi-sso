# Verified emails

`OpenID.email` is whatever address the provider returned. It may not belong to the user.
`OpenID.email_verified` passes on what the provider says about it:

- `True`: verified
- `False`: not verified
- `None`: the provider doesn't say, or we dropped the address

These examples show the difference. The list may be incomplete or out of date, so check your provider's documentation.

| Provider | `email_verified` |
| --- | --- |
| AnyOAuth | `False` unless the profile reports `emailVerified: true` |
| Apple, LinkedIn, Notion, Tidal | As reported by the provider |
| Google | `True`, login fails with `401` otherwise |
| Discord, Bitbucket | `True`, unverified addresses are dropped (`email` is `None`) |
| GitHub | `None` for the public profile email, `True` for the primary email used when there is none |
| Facebook, GitLab, Line, Microsoft, Naver, Seznam, Spotify, Yandex | `None` |

GitLab's `confirmed_at` isn't used, because it describes the account rather than the address.

With the generic provider, it's up to your `response_convertor`.

!!! warning "Spotify"
    Spotify [says](https://developer.spotify.com/business/documentation/web-api/reference/get-current-users-profile) its
    emails are unverified. Anyone can sign up with someone else's address.

!!! warning "Microsoft"
    The default `common` tenant accepts accounts from any organization, and an organization's admins control
    their users' email. Set `tenant` to accept only your own organization. Microsoft
    [advises against](https://learn.microsoft.com/en-us/entra/identity-platform/claims-validation) using email for
    authorization.

## Linking accounts

Identify users by `provider` and `id`, not by `email`. Link a login to an existing account by email only if the
address is verified on both sides:

```python
user = find_user(openid.provider, openid.id)
if user is None and openid.email and openid.email_verified:
    user = find_user_by_verified_email(openid.email)
```

Otherwise, someone could register in your app with another person's address and wait for them to log in.

If `email_verified` isn't `True`, verify the address yourself, e.g. by sending a confirmation link.
