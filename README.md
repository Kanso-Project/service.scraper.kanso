# Kanso Scrapers (`service.scraper.kanso`)

Standalone anime **Torrent** and **Embed** scraper module for the **Kanso Project** ecosystem, designed to work seamlessly with:

1. **CocoScrapers-compatible Kodi add-ons (`plugin.video.umbrella`, Fen Light, POV):**
   - Select **Kanso Scrapers** (`service.scraper.kanso`) under *Settings → Provider Accounts → External Providers*.
   - Exposes `kanso.sources()`, `kanso.pack_sources()`, and `kanso.modules.cfscrape` from `lib/kanso/`.
2. **`plugin.video.kanso`:**
   - Provides all 6 Torrent providers (`nyaa`, `animetosho`, `nekobt`, `torrentio`, `bitsearch`, `piratebay`) and 5 Embed providers (`hianime`, `anikoto`, `animepahe`, `gogoanime`, `watchnixtoons2`) with zero circular imports.
3. **External Python programs, CLI & optional local HTTP JSON API:**
   - Bare Python: `PYTHONPATH=lib python3 -m kanso torrents --title "Frieren" --ep 1`
   - Optional local HTTP service (`http.enabled=true` in add-on settings, disabled by default): `GET http://127.0.0.1:5124/health`, `/providers`, `/scrape/torrents`, `/scrape/embeds`.
