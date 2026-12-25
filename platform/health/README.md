# platform/health

A small job on the server that mails you when an app is broken. It is the safety net for
automatic updates: Renovate merges small updates by itself (see "Automatic updates" below),
and if one breaks an app, you hear about it.

| File | What it is |
|---|---|
| `health_check.py` | The check. Installed as `/usr/local/bin/homelab-health-check` |
| `health-check.service`, `health-check.timer` | Run it every 15 minutes, as `rupesh` |
| `50homelab-spool` | Hook for `smartd` (disk health): hands its warnings to the check. Installed in `/etc/smartmontools/run.d/` |
| `install.sh` | Installs the above. Preview by default, `APPLY=1` to do it |
| `test_health_check.py` | Tests: `python3 -m unittest discover -s platform/health` |

## What counts as broken

- An Argo CD app that is not **Healthy** (Degraded, Missing, Progressing, ...), or whose last sync **failed**
- A running pod stuck in **CrashLoopBackOff**, **ImagePullBackOff**, **ErrImagePull** or **CreateContainerConfigError**
- A container killed for using too much memory (**OOMKilled**) in the last 30 minutes

A problem is mailed only when two checks in a row see it (15+ minutes), so a normal rollout
never mails you. Each problem is mailed once, and you get a second mail when it is fixed.
Finished job pods (like the transcode pods) are ignored.

## Disk warnings

`smartd` watches every disk and warns when one starts to fail (bad sectors, failed self-test).
The hook saves the warning in `/var/lib/homelab/health/disk-warnings/`; the next check mails it
and deletes the file only after the mail was sent, so nothing is lost while the network is down.

Test it (sends one real mail within 15 minutes):

```bash
sudo env SMARTD_SUBJECT="test" SMARTD_FULLMESSAGE="only a test" /usr/share/smartmontools/smartd-runner
```

## Mail

Mail goes through the same Gmail account as Grafana and Vaultwarden (the `smtp` secret in
namespace `monitoring`, from `platform/smtp/install.sh`), from and to that address.

## Install

```bash
cd ~/homelab
APPLY=1 ./platform/health/install.sh
homelab-health-check --dry-run     # what is wrong right now ("all healthy")
homelab-health-check --test-mail   # one test mail, to check Gmail works
systemctl list-timers health-check.timer
journalctl -u health-check         # what each run did
```

State (what is pending and what was already mailed) is in `/var/lib/homelab/health/state.json`.

## Automatic updates (renovate.json)

| Update | What happens |
|---|---|
| Minor and patch of an app (e.g. Vaultwarden 1.37 → 1.38) | Renovate merges it by itself when the release is **3 days old** and the **validate** check is green. Argo deploys it. |
| Major (e.g. Nextcloud 34 → 35, Grafana chart 94 → 96) | PR waits for you |
| Postgres, Nextcloud, Argo CD (any update) | PR waits for you. Check the nightly backup first |
| Tools of the GitHub check itself (`.github/workflows`), majors too | Merge by themselves after 3 days and a green check. They never touch the server |

The **validate** check (`.github/workflows/validate.yaml`, steps in `.github/validate.sh`) makes
sure every YAML file parses, every Kubernetes file matches the Kubernetes schema
(kubeconform), the Renovate settings are valid, and the unit tests pass.

**If an automatic update breaks something:** you get a mail. On GitHub open the merged PR,
click **Revert**, and merge the revert PR. Argo puts the old version back.
