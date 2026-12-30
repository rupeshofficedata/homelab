#!/usr/bin/env bash
# validate.sh - the check every pull request must pass (run by .github/workflows/validate.yaml).
# Renovate only auto-merges an update when this passes. You can run it on the server too:
#   .github/validate.sh            (kubeconform part is skipped if kubeconform is not installed)
set -euo pipefail
cd "$(dirname "$0")/.."
fail=0
step(){ printf '\n== %s\n' "$*"; }

step "every YAML file parses"
git ls-files '*.yaml' '*.yml' | python3 -c '
import re, sys, yaml
bad = 0
for f in sys.stdin.read().split():
    try:   # templates (bootstrap/k3s-config.yaml) hold @NAME@ placeholders until a script fills them
        list(yaml.safe_load_all(re.sub(r"@[A-Z0-9_]+@", "x", open(f).read())))
    except Exception as e:
        print(f"BROKEN {f}: {e}"); bad = 1
sys.exit(bad)' || fail=1

step "Kubernetes files match the Kubernetes schema"
if command -v kubeconform >/dev/null; then
  # plain manifests (not Helm values, not kustomization files, not sops secrets) and kustomize output
  files=$(git ls-files 'apps/*.yaml' 'argocd/*.yaml' 'platform/*.yaml' \
          | grep -vE '(^|/)values[^/]*\.yaml$|/kustomization\.yaml$')
  KC=(kubeconform -strict -summary -ignore-missing-schemas
      -schema-location default
      -schema-location 'https://raw.githubusercontent.com/datreeio/CRDs-catalog/main/{{.Group}}/{{.ResourceKind}}_{{.ResourceAPIVersion}}.json')
  # shellcheck disable=SC2086
  "${KC[@]}" $files || fail=1
  for k in $(git ls-files '*/kustomization.yaml'); do
    kubectl kustomize "$(dirname "$k")" | "${KC[@]}" - || fail=1
  done
else
  echo "kubeconform not installed: skipped"
fi

step "Renovate settings are valid"
if command -v npx >/dev/null; then
  npx --yes --package renovate@45 -- renovate-config-validator --strict renovate.json || fail=1
else
  echo "npx not installed: skipped"
fi

step "unit tests"
for d in platform/transcode platform/health platform/downloads platform/gpu-metrics apps/request-status; do
  (cd "$d" && python3 -m unittest -q 2>&1 | tail -2) || fail=1
done
for t in $(git ls-files 'platform/*/test_*.sh'); do bash "$t" >/dev/null || { echo "FAILED $t"; fail=1; }; done

step "result"
if [[ $fail == 0 ]]; then echo "all checks passed"; else echo "SOMETHING FAILED (see above)"; fi
exit $fail
