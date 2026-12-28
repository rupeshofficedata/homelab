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

## Connect Nextcloud

1. In Pocket ID, add a client called `Nextcloud` with this callback URL, and let **all users** use it:

   ```text
   https://nextcloud.<tailnet>.ts.net/apps/user_oidc/code
   ```

2. Turn on **Administration → Configuration → Features → Custom claims** (it is hidden by default). Then, for each
   person, open **Administration → Users** → the person → **Custom claims** tab and add one: key `nextcloud_user`, value = their
   Nextcloud account name (for example `admin`). Without it they cannot sign in to Nextcloud this way.
   The account must already exist in Nextcloud. Nothing creates accounts by itself.
3. On the server: `APPLY=1 ./apps/nextcloud/pocket-id.sh`. It asks for the client ID and secret.

Password login stays on. The script also sets `allow_local_remote_servers`, because Nextcloud normally refuses to talk to
private addresses. The price: signed-in Nextcloud users could make it send requests to other apps on this server.
That is fine for family accounts. Do not give strangers an account.

To undo it: `occ app:disable user_oidc` and `occ config:system:delete allow_local_remote_servers`.

## Connect Grafana

Only for admins. Grafana lets in people from the Pocket ID group `admins` and refuses everyone else.

1. In Pocket ID, open **Administration → User Groups** and add a group with the name `admins` (small letters). Add yourself to it.
2. Add a client called `Grafana` (not public), with this callback URL, and give the group `admins` access:

   ```text
   https://grafana.<tailnet>.ts.net/login/generic_oauth
   ```

3. On the server: `APPLY=1 ./platform/monitoring/pocket-id.sh`. It asks for the client ID and secret.
   Commit the new file `secrets/grafana-pocket-id.enc.yaml`.

Password login stays on. To undo it: `kubectl -n monitoring delete secret grafana-pocket-id`, then restart Grafana.

## Homarr

Not connected. Homarr only accepts the public address, which the server cannot reach. It stays signed in for a year instead.

## Someone lost their passkey

An admin can make a one-time sign-in code under **Administration → Users**. If the only admin is locked out:

```bash
kubectl -n pocket-id exec deploy/pocket-id -- /app/pocket-id one-time-access-token USERNAME
```

## Backup

The nightly backup saves the data (tag `pocket-id`). A restore also needs `secrets/pocket-id.enc.yaml`.
