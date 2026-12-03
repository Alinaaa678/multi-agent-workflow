# Campus Lost & Found

## Start locally

From the repository root, use Python 3.10 or newer with SQLite 3.38 or newer. Install the pinned dependencies in a virtual environment and start Flask:

```sh
python -m pip install -r requirements.txt
python -m src.app --host 127.0.0.1 --port 5000 --db campus.sqlite3
```

Open http://127.0.0.1:5000/. Use a writable database path whose parent directory already exists. The server creates the tables at startup. Reuse the same file to retain accounts, sessions, posts, and claims across restarts.

## Browser workflow

Anyone can search and open lost-item notices. Register and sign in to publish, request a claim on someone else's item, edit your nickname, or view your own posts and claims. When publishing, enter the local date and time and check the UTC offset that applied when and where the item was lost. The form defaults to `+08:00`; item details show UTC. Do not include private contact details in public notices.

The browser holds the session token in memory, so refreshing requires signing in again. Signing out clears personal records and forms and prevents stale protected responses from restoring them. If you open another item while a claim is pending, the earlier response cannot clear the new draft or change its form messages. Switching items does not cancel a claim already sent; check My claims for its result.

Saving a nickname disables Reload profile until the save finishes and ignores any pending reload response, so it cannot restore an earlier nickname or show an outdated error. If reloads overlap, only the most recent request can update the profile or its status message.

## API behavior

The frozen contract is in [requirements.json](requirements.json). Routes are under `/api/v1`. Send JSON objects for writes with fields. Successful responses contain `ok: true` and `data`; failures contain `ok: false` and `error` with `code`, `field`, and `message`. Login returns `data.token`; send it as `Authorization: Bearer <token>` on protected routes. Passwords are stored as Argon2id hashes and session tokens as digests. A new sign-in replaces the prior session for that account. Sessions expire after 24 hours, and sign-out revokes the current session. The API does not use authentication cookies.

- **Search and paging:** Keyword matches a literal substring of the name or description; location matches a literal substring of the location. Both filters must match when supplied. Blank filters do not restrict results. SQLite case folding is ASCII-only. Defaults are `page=1` and `page_size=20`; page size must be 1–100. Results are ordered by descending ID. Responses include `items`, `total`, `page`, and `page_size`; pages beyond the end have empty `items`.
- **Publication:** `lost_at` requires seconds and either `Z` or a numeric offset, with an optional fraction of up to six digits. For example, `2026-12-01T08:30:00+08:00` is returned as `2026-12-01T00:30:00Z`. Invalid timestamps do not create rows. Published items start in `waiting`. The server ignores `publisher_id` in the JSON body or query string and uses the authenticated user's ID. An otherwise valid authenticated publication returns HTTP 201.
- **Validation:** Authentication comes first on matched protected routes. Missing required keys return `REQUIRED_FIELD`; invalid values, including null or blank `lost_at`, return `INVALID_FIELD`. Profile updates targeting another user return `FORBIDDEN`. Users cannot claim their own posts or submit duplicate claims for the same item.

## Acceptance testing

The earlier candidate rejected publication requests that supplied `publisher_id`. The current source ignores that field instead. The earlier failing test report applies to the earlier candidate; it does not verify the current source.

From the repository root, with dependencies installed and localhost networking available:

```sh
python -m unittest discover -s tests -p test_contract.py -v
```

The suite starts its own localhost HTTP servers and uses temporary SQLite databases. No manually started server is needed.

## Scope and limitations

Claims remain `pending`; there is no approval, handover, or item-closing workflow. The application does not provide campus identity verification, password recovery, attachments, moderation, or built-in rate limiting. The Flask development server is for local use. For deployment, use a production WSGI server over HTTPS, restrict access to the SQLite file, and arrange backups.
