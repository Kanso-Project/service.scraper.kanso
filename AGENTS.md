# `service.scraper.kanso` Agent Rules (`AGENTS.md`)

> **Master Rules:** Follow [`../development.kanso/AGENTS.md`](../development.kanso/AGENTS.md) ([GitHub](https://github.com/Kanso-Project/development.kanso/blob/main/AGENTS.md)). Place optional machine-local notes in gitignored `AGENTS.local.md`.

## 1. Standalone Verification & Test Commands

```bash
ruff check --select E9,F63,F7,F82,F811,F405,F541 .
python3 -W default -m pytest tests -v
python3 -m compileall -q .
PYTHONPATH=lib python3 -m kanso --help
```

## 2. Purpose & Extension Points (`addon.xml`)

- **Add-on ID:** `service.scraper.kanso` (*Kanso Scrapers*, published to `omega/` and `piers/`).
- **Extensions (strict order so repo browsing stays visible):**
  1. `xbmc.service` (`scraper_service.py`) — opt-in local HTTP JSON API (`:5124`, disabled by default).
  2. `xbmc.python.pluginsource` (`scraper_default.py`, `<provides>executable</provides>`).
  3. `xbmc.python.module` (`lib`) — exports `lib/kanso/` (CocoScrapers/Umbrella-compatible + `plugin.video.kanso` + CLI).

## 3. Dependency (`C-27`) & IPC Contracts

- **`<requires>`:** `xbmc.python` (`3.0.1`), `script.module.beautifulsoup4`, `service.kanso`, and `service.kanso.megacloud` only.
- **Don't** add `<import addon="plugin.video.kanso"/>` or import `resources.*` from `plugin.video.kanso` inside `lib/kanso/`.
- **Do** expose `kanso.sources(specified_folders=None, ret_all=False)`, `kanso.enabledCheck(module_name)`, `kanso.pack_sources()`, and `kanso.modules.cfscrape` for CocoScrapers-compatible consumers, and sync settings via `kanso.scraper_settings_epoch`.

## 4. Key Entrypoints & Providers

- Root entrypoints: `scraper_service.py`, `scraper_default.py` (never inside `lib/`).
- `lib/kanso/sources_kanso/torrents/`: 6 core Torrent providers (`nyaa`, `animetosho`, `nekobt`, `torrentio`, `bitsearch`, `piratebay`) + 2 curated anime release providers (`seadex`, `tsukihime`). *(Legacy bridge copies of SeaDex/TsukiHime in `plugin.video.kanso` are tracked for consolidation in `development.kanso/docs/IDEAS_AND_ROADMAP.md`.)*
- `lib/kanso/sources_kanso/embeds/`: 5 Embed providers (`hianime`, `anikoto`, `animepahe`, `gogoanime`, `watchnixtoons2`).

## 5. Repository Invariants (Don't / Do)

- **Zero `lib/` Entrypoint Shadowing:** **Don't** place `default.py` or `service.py` inside `lib/` (shadows other add-ons on Kodi's shared `sys.path`). **Do** keep only `lib/kanso/` inside `lib/`.
- **Zero-`soupsieve` BS4:** **Don't** call `.select()` or `.select_one()`. **Do** use `.find()` and `.find_all()`.
- **String ID Hygiene:** **Don't** allocate IDs in skin-reserved `#31000–#31999`. **Do** keep module UI strings strictly in `#32000–#32999` (`resources/language/resource.language.en_gb/strings.po`).
- **Live Domain Verification:** **Don't** add domains or mirrors from homepage HTTP 200 alone. **Do** verify search, episode, embed, and media endpoints live before editing `domains.json`.
- **Host-Scoped MegaPlay Negative Cache (`C-60`):** **Don't** key `kanso.megaplay.dead` solely by `(mal_id, lang)`. **Do** scope `_series_cache_key()` by normalized lowercase hostname (`host:mal_id:lang`) and ignore legacy 2-part keys so one dead embed host never poisons another.
- **Git Signing:** Pass `--no-gpg-sign` on `git commit` and `--no-sign` on `git tag` in automated environments without GPG access.

See [README.md](README.md) for CLI and optional HTTP API usage.
