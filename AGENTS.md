# `service.scraper.kanso` — Agent Guidelines

- Leaf module invariant: `lib/kanso/` MUST have **ZERO imports from `plugin.video.kanso` (`resources.*`)**.
- Zero `soupsieve` invariant: Never call `.select()` or `.select_one()` on BeautifulSoup objects; always use `.find()` / `.find_all()`.
- CocoScrapers / Umbrella contract: `lib/kanso/__init__.py` MUST expose `sources(specified_folders=None, ret_all=False)`, `enabledCheck(module_name)`, and `pack_sources()`, and `lib/kanso/modules/cfscrape.py` MUST remain importable.
- Kodi 22 (Piers) service invariant: `http.enabled` defaults to `false` (zero idle threads/sockets when disabled), all background threads are daemonized, and shutdown uses `waitForAbort()`.
- Commits must use `git commit --no-gpg-sign`.
