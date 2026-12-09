# platform/smtp/

Email for the apps, sent through a Gmail account. Gmail needs an **app password**
(Google account, Security, 2-Step Verification on, then https://myaccount.google.com/apppasswords).

| App | What it sends | Where the settings live |
|---|---|---|
| Vaultwarden | password hint, new-device login alerts, invites, email 2FA | secret `vaultwarden/smtp` (this folder) |
| Grafana | alerts, "forgot password" | secret `monitoring/smtp` (this folder) |
| Nextcloud | password reset, shares, notifications | its admin page: Administration settings, Basic settings, Email server |
| Immich | album shares, notifications (Immich has no "forgot password") | its admin page: Administration, Settings, Notification Settings, Email |
| Jellyfin | nothing: "forgot password" writes a PIN file on the server instead | — |

## Set it up

```bash
./platform/smtp/install.sh            # preview
APPLY=1 ./platform/smtp/install.sh    # asks for the address and the app password (hidden)
git add secrets/smtp-*.enc.yaml && git commit   # the files are encrypted
```

Run it again to change the account or the password. The apps read the secret as
**optional**: without it they run normally, just without email.

## Values for the admin pages (Nextcloud, Immich)

| Field | Value |
|---|---|
| Server | `smtp.gmail.com` |
| Port | `465` |
| Encryption | SSL / TLS (Immich: "Ignore certificate errors" off) |
| User | the Gmail address |
| Password | the app password |
| From | the Gmail address |
