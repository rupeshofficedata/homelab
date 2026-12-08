# llm/

A private ChatGPT-style chat that runs on the GTX 1080.

| File | What it is |
|---|---|
| `llama-swap.yaml` | **llama-swap** + **llama.cpp**: loads a model onto the GPU when asked, unloads it after 15 idle minutes |
| `open-webui.yaml` | **Open WebUI**: the chat page, plus a private port (30880 on `127.0.0.1`) |
| `install.sh` | Creates the encrypted session key `secrets/open-webui.enc.yaml` and sends it to the cluster |

## Before the first start

1. **The GPU must be set up** (`argocd/apps/nvidia-gpu.yaml`). llama-swap takes one of the 4 GPU time-slices.
2. **Put a model on the SSD.** Models live in `/var/lib/homelab/models` on the host (an SSD loads them much faster than the HDD):

   ```bash
   sudo install -d -o "$USER" /var/lib/homelab/models
   cd /var/lib/homelab/models
   curl -fL -C - -o Qwen3-8B-Q4_K_M.gguf \
     https://huggingface.co/Qwen/Qwen3-8B-GGUF/resolve/main/Qwen3-8B-Q4_K_M.gguf
   echo "d98cdcbd03e17ce47681435b5150e34c1417f50b5c0019dd560e4882c5745785  Qwen3-8B-Q4_K_M.gguf" | sha256sum -c -
   ```
   Keep spare models in `/srv/homelab/models` (HDD) and copy one over when you want it.
3. **Create the secret:** `APPLY=1 ./apps/llm/install.sh`

## Open it

Publish it: `sudo tailscale serve --bg --tcp 3000 tcp://127.0.0.1:30880`.
Then open `http://<tailscale-ip>:3000` and **create the admin account straight away**: the first account becomes the admin.

## Add or change a model

Add an entry under `models:` in `llama-swap.yaml`, bump `config-rev`, commit. Argo CD restarts llama-swap.
Rules for this card (8 GB, Pascal): 7-9B models at Q4_K_M, context 8192; CUDA 12 images only.

| Measured (Qwen3-8B Q4_K_M) | |
|---|---|
| Layers on GPU | 37/37 |
| VRAM | about 6 GB (4.5 GB weights + 1.2 GB context) |
| Speed | about 39 tokens/s |
