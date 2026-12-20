# browser

A headless Chromium that Claude Code can drive, for jobs that can only be done in a web page
(Homarr boards, Jellyfin and Seerr settings). It is the official Playwright MCP image
(`mcr.microsoft.com/playwright/mcp`), which runs as a normal user with Chromium inside.

- **Off by default.** Git says 0 copies; Argo CD does not change the copy count, so the script can.
- **Only the server can use it.** NodePort `30931` answers on `127.0.0.1` only, it is not published on
  Tailscale, and a NetworkPolicy keeps other pods out.
- **Sign-ins are kept** in a small volume (`browser-profile`), so you sign in once per app.
- Uses about 300–600 MB of memory while on; limit 1.5 GB.

## Use

```bash
./apps/browser/browser.sh up       # start; Claude Code connects to http://127.0.0.1:30931/mcp
./apps/browser/browser.sh down     # stop (sign-ins kept)
./apps/browser/browser.sh status
```

Claude Code knows it as the MCP server `browser` (added once on the server with
`claude mcp add --transport http -s local browser http://127.0.0.1:30931/mcp`).
It opens the apps by their cluster names, for example `http://homarr.homarr:7575`
(the server cannot open its own `ts.net` names).

## Signing in (your password never goes through the chat)

1. Claude opens the app's sign-in page in the browser.
2. On the server: `./apps/browser/browser.sh login` (keeps a tunnel open until Ctrl+C).
3. On your laptop: `ssh -L 9222:127.0.0.1:9222 homelab`
4. In Chrome on the laptop: `chrome://inspect` → **Configure…** → add `localhost:9222` → click
   **inspect** under the sign-in tab. Type your username and password in the page shown, then close it.

To forget all sign-ins: `browser.sh down`, then delete the `browser-profile` volume
(`kubectl -n browser delete pvc browser-profile`); Argo CD makes a new empty one.
