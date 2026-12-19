# SentinelTrace Upload Guard (Chrome / Edge, Manifest V3)

Holds every file you pick or drop on a web page, asks the SentinelTrace API whether it may go, and
blocks registered secret files. Only file names, sizes and SHA-256 hashes leave the browser, never contents.
Each attempt, allowed or blocked, is also reported to the API with the site's hostname so the engine can score it.

## Install
1. Open `chrome://extensions` (Edge: `edge://extensions`).
2. Turn on **Developer mode**.
3. Click **Load unpacked** and pick this `extension` folder.
4. Reload any tabs that were already open.

## Sign in first
The API uses a cookie session. In the same browser profile, sign in once on the **API origin**, for
example `http://127.0.0.1:8000/api/v1/live-demo/console`. Use exactly the same host as in the options
(`127.0.0.1` and `localhost` have separate cookies). Sessions expire when idle; then the extension is in
offline mode until you sign in again.

## Options
| Field | Default | Meaning |
|---|---|---|
| API base URL | `http://127.0.0.1:8000` | A custom address asks for permission when saved |
| Employee ID | `AA0000` | Who attempts are reported as (a signed-in demo employee account overrides it on the server) |
| Hash files up to (MB) | 50 | Larger files are checked by name only |

## Try it
1. Start the API, sign in, and from the repo root run `python -m http.server 8080 -d extension/test`.
2. Open `http://127.0.0.1:8080/upload-test.html`.
3. Choose or drop `data/demo_files/client_database_export.csv`: expect a red block message and no
   "received" line.
4. Copy it, rename the copy (for example `holiday.csv`) and try again: still blocked (by hash).
5. `data/demo_files/team_lunch_menu.txt` passes with no message.

## Offline behaviour
The secret hashes and name patterns are fetched at startup and every 10 minutes and cached. If the API
cannot be reached (network error, timeout, not signed in, server error), a cached hash or name pattern
still blocks and the message says it was decided offline. **Everything else is allowed.** If nothing was
ever cached, everything is allowed with no message. Offline attempts are not queued for later reporting.

## Limits
- Covers only browsers (and profiles) with this extension installed and enabled. A user can disable it.
  Incognito / InPrivate needs "Allow in incognito" switched on for it.
- Cannot see typed or pasted text, or files pasted from the clipboard.
- Dragging a file from the desktop onto a page is covered; OS-level copies (USB, sync clients, other apps) are not.
- Dropped folders are not checked. Uploads using the File System Access API (`showOpenFilePicker`) or
  inputs inside closed shadow roots are not seen.
- Files above the size cap are checked by name only, so a renamed large secret passes.
- Offline mode knows only registered hashes and patterns. A secret that was edited at all has a new hash
  and is caught only if its name still matches.
- An allowed file is replayed to the page as script-generated events. A site that insists on trusted
  events may ignore it.
- If the extension itself fails (for example it was reloaded and the tab was not), the file is allowed.
- Some browser pages (`chrome://`, the extension store) do not allow extensions.

## Tests
`node --test extension/tests/*.test.js` from the repo root (no dependencies). The block/allow flow runs
against a small fake DOM, not a real browser.
