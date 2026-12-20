# Kanso Scrapers (`service.scraper.kanso`)

Standalone anime **Torrent** and **Embed** scraper module for the **Kanso-Project** Kodi 21 (**Omega**) and Kodi 22 (**Piers**) ecosystem, designed to work cleanly with:

1. **CocoScrapers-compatible Kodi add-ons (`plugin.video.umbrella`, Fen Light, POV):**
   - Select **Kanso Scrapers** (`service.scraper.kanso`) under *Settings → Provider Accounts → External Providers*.
   - Exposes `kanso.sources()`, `kanso.pack_sources()`, and `kanso.modules.cfscrape` from `lib/kanso/`.
2. **[`plugin.video.kanso`](https://github.com/Kanso-Project/plugin.video.kanso):**
   - Provides 6 core Torrent providers (`nyaa`, `animetosho`, `nekobt`, `torrentio`, `bitsearch`, `piratebay`), 2 curated release providers (`seadex`, `tsukihime`), and 5 Embed providers (`hianime`, `anikoto`, `animepahe`, `gogoanime`, `watchnixtoons2`) with zero circular imports. *(Legacy `plugin.video.kanso` bridge copies of SeaDex & TsukiHime are tracked for full consolidation in [`development.kanso/docs/IDEAS_AND_ROADMAP.md`](https://github.com/Kanso-Project/development.kanso/blob/main/docs/IDEAS_AND_ROADMAP.md).)*
3. **Standalone Python CLI & Optional Local HTTP JSON API:**
   - Bare Python CLI: `PYTHONPATH=lib python3 -m kanso torrents --title "Frieren" --ep 1`
   - Optional local HTTP service (`http.enabled=true` in add-on settings, disabled by default): `GET http://127.0.0.1:5124/health`, `/providers`, `/scrape/torrents`, `/scrape/embeds`.

## Verification

```bash
ruff check --select E9,F63,F7,F82,F811,F405,F541 .
python3 -W default -m pytest tests -v
python3 -m compileall -q .
```

See [AGENTS.md](AGENTS.md) and [`Kanso-Project/development.kanso`](https://github.com/Kanso-Project/development.kanso).

## License

Licensed under **GPL-3.0-or-later** (see [LICENSE.txt](LICENSE.txt)).
