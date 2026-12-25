#!/usr/bin/env python3
"""health_check.py - email Rupesh when an app is broken (see README.md).

Every 15 minutes (health-check.timer) it reads the Argo CD apps and all pods and lists problems:
  - an Argo app that is not Healthy (Degraded, Missing, Progressing, ...) or whose last sync Failed
  - a running pod stuck in CrashLoopBackOff / ImagePullBackOff / ErrImagePull / CreateContainerConfigError
  - a container killed for using too much memory (OOMKilled) in the last 30 minutes
A problem must be seen on two runs in a row before it is mailed (so a normal 2-minute rollout
never mails), it is mailed once, and you get a second mail when it is fixed.

It also mails disk warnings: smartd (the disk health service) runs the hook 50homelab-spool, which
drops each warning as a *.msg file in SPOOL. A file is deleted only after its mail was sent, so a
warning raised while Gmail or the cluster is down is mailed later.

Mail goes through the Gmail account in the `smtp` secret (namespace monitoring, made by
platform/smtp/install.sh), from and to the same address.

  health_check.py            check, and mail if needed
  health_check.py --dry-run  print what is wrong now; no mail, no state change
  health_check.py --test-mail  send one test mail (to check the Gmail settings)
"""
import glob
import json
import os
import smtplib
import subprocess
import sys
from base64 import b64decode
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage

STATE = os.environ.get("HEALTH_STATE", "/var/lib/homelab/health/state.json")
SPOOL = os.environ.get("HEALTH_SPOOL", "/var/lib/homelab/health/disk-warnings")
BAD_WAITING = {"CrashLoopBackOff", "ImagePullBackOff", "ErrImagePull", "CreateContainerConfigError"}
OOM_WINDOW = timedelta(minutes=30)


def find_problems(apps, pods, now):
    """Return a sorted list of one-line problem descriptions."""
    out = []
    for a in apps:
        name, st = a["metadata"]["name"], a.get("status", {})
        health = st.get("health", {}).get("status", "Unknown")
        if health != "Healthy":
            out.append(f"app {name}: {health}")
        op = st.get("operationState", {})
        if op.get("phase") in ("Failed", "Error"):
            out.append(f"app {name}: sync {op['phase']} ({op.get('message', '').strip()[:200]})")
    for p in pods:
        st = p.get("status", {})
        if st.get("phase") in ("Succeeded", "Failed"):
            continue                       # finished job pods (e.g. transcode) are not services
        where = f"pod {p['metadata']['namespace']}/{p['metadata']['name']}"
        for cs in st.get("containerStatuses") or []:
            reason = cs.get("state", {}).get("waiting", {}).get("reason")
            if reason in BAD_WAITING:
                out.append(f"{where}: {reason}")
            last = cs.get("lastState", {}).get("terminated", {})
            if last.get("reason") == "OOMKilled" and last.get("finishedAt"):
                at = datetime.strptime(last["finishedAt"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
                if now - at <= OOM_WINDOW:
                    out.append(f"{where}: OOMKilled (out of memory) in the last 30 min")
    return sorted(set(out))


def decide(state, current):
    """Return (newly alerted, fixed, new state). A problem alerts on its second sighting in a row."""
    pending, alerted = set(state.get("pending", [])), set(state.get("alerted", []))
    cur = set(current)
    new = sorted((cur & pending) - alerted)
    fixed = sorted(alerted - cur)
    return new, fixed, {"pending": sorted(cur), "alerted": sorted((alerted & cur) | set(new))}


def message(new, fixed):
    if new:
        subj = f"HomeLab: {len(new)} problem{'s' if len(new) > 1 else ''}"
    else:
        subj = "HomeLab: all fixed"
    lines = []
    if new:
        lines += ["Broken for 15+ minutes:", *[f"  - {x}" for x in new], ""]
    if fixed:
        lines += ["Fixed now:", *[f"  - {x}" for x in fixed], ""]
    lines += ["Details: Argo CD (kubectl -n argocd get applications) and",
              "kubectl get pods -A. If an update caused it, revert that PR on GitHub."]
    return subj, "\n".join(lines)


def load_state(path):
    """The saved state, or {} when the file is missing or empty (first run)."""
    try:
        with open(path) as f:
            return json.loads(f.read() or "{}")
    except FileNotFoundError:
        return {}


def kubectl_json(*args):
    out = subprocess.run(["kubectl", *args, "-o", "json"], check=True, capture_output=True, text=True).stdout
    return json.loads(out)


def smtp_mode(port):
    """Port 465 is encrypted from the first byte (Gmail's default here); 587 and 25 use STARTTLS."""
    return "ssl" if port == 465 else "starttls"


def send(subj, body):
    s = kubectl_json("get", "secret", "smtp", "-n", "monitoring")["data"]
    v = {k: b64decode(x).decode() for k, x in s.items()}
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = subj, v["from"], v["from"]
    msg.set_content(body)
    port = int(v["port"])
    if smtp_mode(port) == "ssl":
        conn = smtplib.SMTP_SSL(v["host"], port, timeout=30)
    else:
        conn = smtplib.SMTP(v["host"], port, timeout=30)
        conn.starttls()
    with conn as m:
        m.login(v["username"], v["password"])
        m.send_message(msg)


def mail_disk_warnings(spool, mailer):
    """Mail every waiting disk warning (first line = subject, rest = text), oldest first. Return how many."""
    paths = sorted(glob.glob(os.path.join(spool, "*.msg")), key=os.path.getmtime)
    for path in paths:
        with open(path, errors="replace") as f:
            subject, _, body = f.read().partition("\n")
        mailer(f"HomeLab disk warning: {subject.strip() or 'no details'}", body.strip() or "(no text)")
        os.remove(path)                    # only reached when the mail went out
    return len(paths)


def main(argv):
    if "--test-mail" in argv:
        send("HomeLab: test mail from the health check", "If you can read this, problem mails will reach you.")
        print("test mail sent")
        return 0
    if "--dry-run" not in argv:
        sent = mail_disk_warnings(SPOOL, send)
        if sent:
            print(f"mailed: {sent} disk warning(s)")
    now = datetime.now(timezone.utc)
    problems = find_problems(kubectl_json("get", "applications", "-n", "argocd")["items"],
                             kubectl_json("get", "pods", "-A")["items"], now)
    if "--dry-run" in argv:
        print("\n".join(problems) or "all healthy")
        return 0
    state = load_state(STATE)
    new, fixed, state = decide(state, problems)
    if new or fixed:
        send(*message(new, fixed))         # if mail fails, keep the old state so the next run retries
        print(f"mailed: {len(new)} new, {len(fixed)} fixed")
    tmp = STATE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(state, f)
    os.replace(tmp, STATE)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
