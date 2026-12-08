#!/usr/bin/env bash
# install.sh - prepare the private settings for the LLM chat (Open WebUI).
# It stores Open WebUI's session key as an encrypted secret.
# Run it once, before Argo CD deploys the app (argocd/apps/llm.yaml).
# Preview by default. Use APPLY=1 to do it.
source "$(dirname "$0")/../../bootstrap/scripts/lib.sh"
need kubectl sops openssl

SECRET_FILE=secrets/open-webui.enc.yaml

private_settings() {
  cat <<YAML
apiVersion: v1
kind: Secret
metadata: {name: open-webui-private, namespace: llm}
stringData: {WEBUI_SECRET_KEY: "$(openssl rand -hex 32)"}
YAML
}

create_namespace llm
create_secret_file "$SECRET_FILE" private_settings
apply_secret "$SECRET_FILE"
