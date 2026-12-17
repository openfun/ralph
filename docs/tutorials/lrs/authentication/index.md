
# Authentication

The API server supports the following authentication methods:

- [HTTP basic authentication](basic.md)
- [OpenID Connect authentication](oidc.md) on top of OAuth2.0

Either one or both can be enabled for Ralph LRS using the environment variable `RALPH_RUNSERVER_AUTH_BACKENDS`:

```bash
RALPH_RUNSERVER_AUTH_BACKENDS=basic,oidc
```

Only enabled backends run. A Bearer token on a Basic-only LRS does not
contact the identity provider; a Basic header on an OIDC-only LRS does
not read `auth.json`.
