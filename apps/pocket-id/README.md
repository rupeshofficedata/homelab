# Pocket ID: one sign-in for the apps

[Pocket ID](https://pocket-id.org) lets everyone sign in with a **passkey** (Face ID, fingerprint, or one saved in
Bitwarden) instead of a password. Address: `https://id.<tailnet>.ts.net`, only inside Tailscale.

The apps keep their normal passwords as a backup, in case Pocket ID is down.

## First start

1. In the Tailscale admin console: add `svc:id` to the policy ([`docs/tailscale-policy.hujson`](../../docs/tailscale-policy.hujson))
   and define the service `id` with port `tcp:443` (Services tab).
2. `APPLY=1 ./bootstrap/scripts/06-tailscale-services.sh` on the server.
3. **At once**, open the address and create the admin account: the first visitor becomes the admin.
   Add a passkey, then a second one on another device or in Bitwarden.
4. Add the family under **Administration → Users**. Use the **same email address** as in Immich, or the accounts don't match.

## Connect Immich

In Pocket ID, add a client called `Immich` with these callback URLs:

```text
https://immich.<tailnet>.ts.net/auth/login
https://immich.<tailnet>.ts.net/user-settings
app.immich:///oauth-callback
```

In Immich: **Administration → Settings → Authentication Settings → OAuth**

| Field | Value |
|---|---|
| Issuer URL | `http://pocket-id.pocket-id.svc.cluster.local:1411/.well-known/openid-configuration` |
| Client ID, Client Secret | from Pocket ID |
| Button text | `Sign in with Pocket ID` |
| Auto register | **off** (only people who already have an Immich account get in) |
| Allow insecure requests | **on** |

Keep **password login on**.

**Why the odd address and "insecure"?** The server cannot reach its own Tailscale names, so Immich talks to Pocket ID
inside the cluster, over plain http that never leaves this machine. Browsers and phones always use https.
Other apps use the same address. It must end in `/.well-known/openid-configuration`.

## Someone lost their passkey

An admin can make a one-time sign-in code under **Administration → Users**. If the only admin is locked out:

```bash
kubectl -n pocket-id exec deploy/pocket-id -- /app/pocket-id one-time-access-token USERNAME
```

## Backup

The nightly backup saves the data (tag `pocket-id`). A restore also needs `secrets/pocket-id.enc.yaml`.
