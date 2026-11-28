# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

Usage, requirements and options are in @README.md.

The repo has no tests, linter config or build step.

Always commit each finished feature or bug fix, without waiting to be asked. Never add `Co-Authored-By` trailers or any other attribution to commit messages.

## Architecture

- `results.py` handles the whole pipeline: `read_mhtml` → `parse_riders` / `parse_meta` → `clubs.csv` overrides → `fetch_profile` per rider (gender splits the tables, plus avatar, age, weight, height, racing score, level, lifetime distance, FTP, power source and platform) → `write_csv` and `render_page`.
  - `ResultsParser` collects every `<tr>` as a list of cells, where each cell is a list of text fragments. `parse_riders` relies on positional cell indexes in Zwift's results table (`row[2]` = name+HR, `row[3]` = time+gap, `row[4]` = watts+W/kg, `row[5:8]` = 20 min, 5 min and 15 s peaks). Any change to Zwift's markup breaks parsing here first.
  - `parse_meta` strips the page to text lines and pulls the tagline, date and course out with regexes. The year comes from the MHTML `Date` header.
  - Club tags are parsed out of rider names (`CLUB_PATTERNS`), expanded through `CLUB_NAMES`, then overridden by `clubs.csv` (`name,club`, with names matched case- and whitespace-insensitively).
  - Place and gap are recomputed separately for each gender table, in both the HTML and the CSV.
- `COLUMNS` in `results.py` is the single definition of the table columns: CSS class, EN/UK titles, unit, sort key and EN/UK heading tooltip. `render_head` and `render_rows` must stay consistent with it, and each column's `c-*` class is styled in `template.html`.
- `template.html` holds the page layout, CSS and vanilla JS. Python substitutes `{{key}}` placeholders (HTML-escaped values from `parse_meta`, plus `title`, `event_url`, `zwift_url` and `youtube_url`) and `{{tables}}` (raw HTML).
  - The Men and Women tables sit behind tabs (`render_tables`); `showSheet` in the JS switches them and shows Race insights (built from men only) on the Men tab alone.
  - The JS sorts rows by the `data-<sort key>` attributes emitted by `render_rows` (numeric except `name`, `club`, `source` and `platform`). There are no filters.
  - Translations: any element with `data-uk` swaps its text (and `data-uk-title` its `title` tooltip) when the user switches language. Add both languages for new user-visible text; on the Python side, use the `uk()` helper.
- `zwift_token.py` gets a bearer token without a password. It decrypts Chrome's cookies (Keychain "Chrome Safe Storage" key, AES-CBC), then runs Keycloak's OAuth code+PKCE flow with the `zwift-public` client to exchange the SSO session for an access token. It only works on macOS.
