# plugins/

Search plugins for qBittorrent. They are kept here so a rebuilt server gets them back with `../install-plugins.sh`.

Each plugin was read before it was added. They only read the search site's own pages or API. They do not start programs, open raw sockets or write files.

| File | Source | Site | Notes |
|---|---|---|---|
| `animetosho.py` | [Phlexis96/qBitTorrent-animetosho-search-plugin](https://github.com/Phlexis96/qBitTorrent-animetosho-search-plugin) | Anime | JSON feed |
| `yts.py` | [lazulyra/qbit-plugins](https://codeberg.org/lazulyra/qbit-plugins) | Movies | YTS API |
| `bitsearch.py` | [BurningMop](https://github.com/BurningMop/qBittorrent-Search-Plugins) | General | |
| `thepiratebay.py` | [LightDestory](https://github.com/LightDestory/qBittorrent-Search-Plugins) | General | |
| `therarbg_api.py` | Sophist-UK (see the wiki page) | General | Works without an API key |
| `internetarchive.py` | OyunErbabi (see the wiki page) | Public-domain films, music, books | |
| `nekobt.py` | [tolotp](https://github.com/tolotp) | Anime | |
| `tsukihime.py` | dominc8 (see the wiki page) | Anime | |
| `subsplease.py` | PlutoMonkey (see the wiki page) | Anime | Japanese audio only |
| `dmhy.py` | dchika (see the wiki page) | Anime | Chinese-language site |
| `mikanani.py` | Yun (see the wiki page) | Anime | Chinese-language site |
| `snowfl.py` | [ChocoTonic/snowfl](https://github.com/ChocoTonic/snowfl) | Meta-search | Pinned by checksum. Local changes: magnet links only, and the fallback scrape is limited to snowfl.com. |

## Safety

`SHA256SUMS` lists the exact files and their checksums. It is the only list the install script uses. A file that is not listed, or does not match, is never installed.

## Add or update a plugin

1. Read the plugin code.
2. Copy it into this folder.
3. Update `SHA256SUMS` with `sha256sum`.
4. Run `APPLY=1 ../install-plugins.sh`.

More plugins: <https://github.com/qbittorrent/search-plugins/wiki/Unofficial-search-plugins>. All the public-site plugins were tested with real searches on 2026-12-26. Not kept here:

- Plugins that returned nothing: the site is gone, blocks scripts, or changed its pages. This includes `eztvx.py` (title search needs an OMDb key) and `torrentclaw.py` (now needs an API key), which were here before.
- `aio_free.py`: it can download new code from its author's server and install it, so a checksum does not protect you.
- Private trackers (they need accounts), game sites, and the Prowlarr plugin (it needs a Prowlarr API key).
