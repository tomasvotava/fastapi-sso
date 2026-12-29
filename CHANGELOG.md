## 0.26.0 (2026-12-29)

### BREAKING CHANGE

- the PKCE cookie is now called `__Host-pkce_code_verifier` unless `allow_insecure_http` is set. If you set or read it yourself, use `pkce_cookie_name`.
- the state cookie is now called `__Host-sso_state` unless `allow_insecure_http` is set. If you set or read it yourself, use `state_cookie_name`.

### Fix

- **apple**: send the state cookie with the callback
- reject logins when the userinfo request fails
- harden the PKCE cookie
- bind the state cookie to the app's own host

## 0.25.0 (2026-12-29)

### Feat

- remove python 3.10 support

## 0.24.0 (2026-12-29)

### Feat

- add OpenID.email_verified

## 0.23.1 (2026-12-28)

### Fix

- return only verified emails from Bitbucket, Discord and GitHub (#331)

## 0.23.0 (2026-09-21)

### Feat

- verify signed UserInfo responses against the provider JWKS (#312)

## 0.22.0 (2026-08-31)

### BREAKING CHANGE

- login flows that do not carry the `sso_state` cookie to the
callback now fail with `401 State cookie not found`. Set `requires_state` to
`False` on the instance to opt out, at the cost of CSRF protection.

### Fix

- enforce OAuth state validation by default (#307)

## 0.21.1 (2026-06-22)

## 0.21.0 (2026-02-24)

### Feat

- remove python 3.9 support, add python 3.14 support (#274)

## 0.20.0 (2026-02-04)

### Feat

- Add soundcloud provider (#272)

## 0.19.0 (2025-12-17)

### Fix

- enforce state validation (#267)

## 0.18.0 (2025-03-20)

## 0.17.0 (2024-11-04)

### Feat

- add Discord and Bitbucket providers (#207)

## 0.16.0 (2024-11-04)

### Feat

- utilize async lock to overcome dangerous race conditions (#189)

## 0.15.0 (2024-05-18)

### Fix

- default e-mail `""` was invalid and should be `None` (#166)

## 0.14.2 (2024-04-18)

## 0.14.1 (2024-04-18)

## 0.14.0 (2024-04-03)

### Feat

- add ability to get original userinfo response instead of OpenID (#148)
- **gitlab**: added support for on-premise gitlab (#145)
- added Yandex SSO provider (#146)

### Fix

- do not pass params twice to token request (#147)

## 0.13.1 (2024-04-01)

## 0.13.0 (2024-03-17)

### Feat

- add TwitterSSO to support Twitter (X) login (#139)

## 0.12.2 (2024-03-17)

### Fix

- linkedin API may not return all required data in the response (#138)

## 0.12.1 (2024-02-20)

## 0.12.0 (2024-02-20)

### Feat

- add `id_token` property to support OpenID responses better

## 0.11.0 (2024-02-06)

## 0.10.0 (2024-01-14)

## 0.9.1 (2023-12-04)

### Fix

- only allow pydantic.EmailStr OpenID's email field (#102)

## 0.9.0 (2023-11-24)

### Feat

- obtain github email for users with private email
- autoset OAUTHLIB_INSECURE_TRANSPORT env var (#99)

### Fix

- pass session opened and authenticated

## 0.8.0 (2023-11-24)

### Feat

- add email to default MicrosoftSSO scopes, make it optional

## 0.7.4 (2023-11-24)

## 0.7.3 (2023-11-23)

### Feat

- make `openid_from_response` into an instance method (#59)

## 0.7.2 (2023-08-07)

### Fix

- add User.Read to microsoft provider (#50)

## 0.7.1 (2023-07-26)

## 0.7.0 (2023-07-25)

### Fix

- use legacy typehinting

## 0.6.4 (2023-01-16)

## 0.6.3 (2022-10-22)

## 0.6.2 (2022-07-03)

### Fix

- imports for python 3.7

## 0.6.1 (2022-07-03)

### Feat

- fitbit to list of supported

## 0.5.1 (2022-06-20)

### Feat

- fitbit login support

## 0.5.0 (2022-06-14)

## 0.4.0 (2022-05-30)

## 0.3.0 (2022-05-28)

### Feat

- add requirements
- add microsoft example

### Fix

- Add OpenID to `openid_from_response`
- fix microsoft

## 0.2.13 (2021-11-18)

## 0.2.12 (2021-11-15)

## 0.2.11 (2021-11-15)

## 0.2.10 (2021-09-01)

## 0.2.9 (2021-08-29)

### Fix

- scheme format
- use query params for `code` parameter

## 0.2.3 (2021-03-09)
