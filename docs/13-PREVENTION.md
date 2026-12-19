# 13. Prevention layer

## 1. Purpose

The detection engine tells an analyst that something looks wrong. The
prevention layer tries to stop a known secret file, or a risky destination, at
the point where it would leave.

Two rules:

1. **Secret files are blocked in every lane.** The user's risk does not matter.
2. **Risk only tightens the rest.** A user in a high lane gets held mail and
   blocked domains. A lane never loosens the secret-file rule.

Every exit below is a demo-scale control. None of them is a complete DLP
product. Section 9 lists what is missing.

### Status of each part

| Part | Files | Status |
|---|---|---|
| Policy | `engine/protect/policy.py`, `config/protection.yaml` | Built |
| Shared endpoints (`check-files`, `protected-hashes`, `lane`) | `api/routers/live_demo.py` | Built |
| Portal share decision | `apply_policy()` in `api/live_demo_endpoint.py` | Built. The workspace page hashes files and lists blocked ones. |
| Shared API client for gateway and DNS | `api/prevention_client.py` | Built |
| SMTP gateway | `api/smtp_gateway.py`, `tools/send_test_mail.py` | Built. Tested; not run against a live API. |
| Browser extension | `extension/` | Built. Node tests only; **not yet tried in a real browser**. |
| DNS filter | `api/dns_filter.py` | Built. Tested with a fake API client; not run against a live API. |
| USB blocking | none | **Not built** |

## 2. Architecture

```mermaid
flowchart LR
  subgraph Exits
    P[Portal share]
    M["SMTP gateway :2525"]
    X["Browser extension"]
    D["DNS filter :5353"]
    U["USB (report only)"]
  end

  POL["Policy<br/>engine/protect/policy.py<br/>config/protection.yaml"]
  DEC{"Decision<br/>allow / log / hold / block"}
  EV["POST /live-demo/endpoint-events"]
  ENG["Detection engine<br/>features, rules, ML, score, correlate"]
  LANE["GET /live-demo/lane"]
  DASH["Analyst dashboard"]

  P --> POL
  M --> POL
  X --> POL
  D --> POL
  POL --> DEC
  DEC -- "attempts, blocked or not" --> EV
  U -- "facts after the copy" --> EV
  EV --> ENG
  ENG --> DASH
  ENG --> LANE
  LANE -. tightens .-> M
  LANE -. tightens .-> D
  LANE -. "lane feedback (design)" .-> X
```

A blocked attempt is still evidence. For portal and email events the server
keeps the event, scores it, and records which files were blocked and why.

## 3. Exits

| Exit | What is blocked | How | Honest limits |
|---|---|---|---|
| Portal share | Secret files | Hash, then name pattern | A monitored demo of the share action. The browser cannot write to a phone, so no real transfer is stopped. Files over 25 MB are checked by name only. |
| Email | Secret attachments in any lane. External mail from `AUTO_FLAG` users is held. | Hash and pattern, then lane | Covers only mail sent through this gateway. |
| Web uploads | Secret files chosen for upload | Hash and pattern | Covers only browsers where the extension is installed. Files above its size cap are checked by name only. |
| Domains | Leak platforms and cloud storage, by lane | Domain category and lane | DNS sees domain names only. It cannot see files or page paths. |
| USB | **Nothing** | none | Blocking needs agent-level enforcement. It is not built. The agent reports copies after they happen. |

**Portal page.** The workspace page (`api/live_demo_laptop.py`) computes each
file's SHA-256 in the browser and sends only the digest. It lists blocked files
with the reason and leaves them out of the "sent" list. It sends no hash for a
file over 25 MB, or when the browser offers no Web Crypto (for example, plain
HTTP on a non-localhost address). Those files are checked by name only. The
incident page shows how many files were blocked.

**The server trusts the caller.** `apply_policy()` checks events whose `via`
is `portal`, `smtp` or `extension`. Events with `via` `agent`, or with no
`via`, are treated as facts and are not judged. The check also covers only
`file_copy` and `email_send` events.

## 4. Policy model

All settings live in `config/protection.yaml`. The code is
`engine/protect/policy.py`. It does not import from `api/`.

### 4.1 Secret files

| Check | Source | Behaviour |
|---|---|---|
| SHA-256 hash | `secret_files.hashes` | Checked first. Renaming does not change the hash. |
| Name pattern | `secret_files.name_patterns` | Fallback. Case-insensitive match on the file name. |

The configured patterns are `client_database*`, `product_roadmap*` and
`signing_keys*`. The registered hashes are of the three synthetic secret files
in `data/demo_files/`. The other seven files there are normal.

Limits of this model:

- A renamed file **with** a hash is still blocked.
- A renamed file with **no** hash is not caught.
- A changed file has a new hash. Editing one byte, or zipping the file, gets
  past the hash. Only the name pattern is left then.

### 4.2 Lane tightening

This applies only to non-secret traffic.

| Lane | External mail | Blocked domain categories |
|---|---|---|
| `SUPPRESSED` | allow | none |
| `MONITOR` | allow | none |
| `ANALYST_REVIEW` | allow and record | `leak_platform` |
| `AUTO_FLAG` | hold | `leak_platform`, `cloud_storage` |

- Category names and domains come from `config/domain_categories.yaml`.
- Internal mail domains: `internal_domains` (`dtaa.com`).
- "Hold" is configured as a temporary rejection (450). The mail is not queued.
- The lane is the triage lane of the user's highest-risk live incident. With no
  incident it is `MONITOR`.
- Live incidents are held in the API process. After an API restart the lane
  reads `MONITOR` until new events are ingested for that user.
- The shared client also falls back to `MONITOR` (or the last lane it saw) when
  the API cannot be reached. Lane tightening therefore fails open.

### 4.3 Who is who

| Exit | Mapping | Config key |
|---|---|---|
| Email | Sender address to employee id. Other `<ID>@dtaa.com` senders map to `<ID>`. | `sender_map` |
| DNS | Client IP address to employee id. DNS cannot see accounts. | `client_ip_map` |
| Portal, extension | The signed-in account, if listed. | `config/demo_employees.yaml` |

### 4.4 Content-blind rule

The policy module receives only names, sizes, SHA-256 hashes and domains. It
never receives file contents. No file contents are sent to the engine.

The components at the exits still handle the bytes. A mail gateway receives the
whole message to hash its attachments. The config also names a mailbox folder
(`data/demo_mailbox`) where accepted demo mail is stored. Treat that folder as
sensitive.

### 4.5 Endpoints

All need a session cookie. Base path `/api/v1/live-demo`.

| Endpoint | Use |
|---|---|
| `POST /check-files` | Body `{"files":[{"name","sha256"}]}`, 1 to 200 files. Returns allow or block per file. |
| `GET /protected-hashes` | Hashes and name patterns, so the extension can keep blocking when the API is down. |
| `GET /lane?user_id=` | Lane, risk and confidence. |
| `POST /endpoint-events` | Events in. The response includes `blocked`. |

## 5. Response ladder

| Step | Meaning | Today |
|---|---|---|
| Monitor | Record and score | **Built.** All reported events. |
| Warn | Tell the user before they act | **Not built** as a separate step. |
| Justify | Ask the user for a reason | **Not built.** |
| Restrict | Tighten by risk | **Built in policy.** Applied by the gateway and DNS filter when mail or lookups go through them. |
| Block | Stop the action | **Partly built.** Server decision for secret files. Real stopping depends on the exit (gateway and extension, being built). Portal share is a demo. USB is not blocked. |

Analyst-side response also exists: the automated mitigation pipeline
(`docs/11-MITIGATION.md`). Its remediation target is a mock receiver.

## 6. Data each exit sends to the engine

No exit sends file contents.

| Exit | Sent |
|---|---|
| Portal share | File names, sizes, SHA-256 hashes, device name, timestamp. |
| Portal web links | The full URL and timestamp. |
| USB agent | File names, device events, timestamps. |
| Email | Sender and recipient addresses, attachment names, sizes, hashes, external flag, timestamp. |
| Extension | File names and hashes to `check-files`; events with names, sizes, hashes, timestamps. |
| DNS | Domain and timestamp. |

Hashes are used for the decision. The activity log stores names, sizes and
block reasons, not hashes. It stores recipient counts, not recipient addresses.
The demo email event rows do hold the addresses.

## 7. Run and demo

### 7.1 Setup

```powershell
./scripts/run-local.ps1                 # API on :8000, dashboard on :5173
python tools/make_demo_files.py         # regenerate the 10 demo files
python -m pytest -q tests/test_protection.py
```

The gateway and DNS filter log in to the API with `SENTINEL_AGENT_USER` and
`SENTINEL_AGENT_PASSWORD`, or the git-ignored `agent/agent.local.env`.

### 7.2 Portal share

Open `http://127.0.0.1:8000/api/v1/live-demo/laptop`, sign in, choose "Share
files", pick files from `data/demo_files/` and a connected USB device, and
send. Then check the incident on the dashboard.

### 7.3 SMTP gateway

```powershell
python -m api.smtp_gateway                                   # listens on port 2525
python tools/send_test_mail.py --file client_database_export.csv --rename holiday.txt   # 550, renamed secret
python tools/send_test_mail.py --file team_lunch_menu.txt --to employee2@dtaa.com       # accepted
```

Accepted mail is stored under `data/demo_mailbox/` and never forwarded. Without
the API credentials the gateway still blocks secret files, but assumes `MONITOR`
and records nothing. It does not authenticate senders. Zipped, encrypted or edited
secrets are caught only if the file name matches a secret pattern.

### 7.4 Browser extension

Load `extension/` unpacked in Chrome or Edge. Steps, limits and a manual test page
are in `extension/README.md`. Sign in on the API address first, so the extension
has a session cookie. If it cannot reach the API it blocks from a cached copy of
the registered hashes and name patterns.

Still to check by hand: that the session cookie is sent from the extension, and
that uploads in Gmail and Outlook web are held and released correctly.

### 7.5 DNS filter

```powershell
python -m api.dns_filter                                     # listens on port 5353
nslookup -port=5353 pastebin.com 127.0.0.1                   # sinkholed only if that client's user is at risk
```

Port 5353 is also used by network discovery (mDNS) on many laptops; use
`--port 5354` if it is busy. Only queries sent to this resolver are filtered.
DNS-over-HTTPS and hard-coded IP addresses bypass it. If the API cannot report a
lane, nothing is blocked. The tunnelling signal only logs; it never blocks.

### 7.6 Scripted demo

```powershell
python tools/demo_prevention.py
```

It prints a before/after table using the real policy, gateway and DNS decision
code. It needs no server or network. Direct USB copies show as not blocked.

## 8. Comparison with other tool types

The competitor columns describe general categories. They are not claims about
any vendor or product. **Every competitor cell is unverified.** Check each
against current product documentation before presenting it.

| Question | Classic DLP | UEBA | Risk-adaptive DLP | SentinelTrace today |
|---|---|---|---|---|
| Main aim | Stop sensitive data leaving (to verify) | Find unusual behaviour (to verify) | Change DLP strictness by user risk (to verify) | Detect incidents; block secret files at some exits |
| Looks at file contents | Often (to verify) | Usually not (to verify) | Often (to verify) | No. Names, sizes, hashes, domains |
| Scores behaviour over time | Limited (to verify) | Yes (to verify) | Yes (to verify) | Yes |
| Blocks actions | Yes (to verify) | Usually alerts only (to verify) | Yes (to verify) | Secret files and by-lane tightening at demo exits |
| USB enforcement | Common (to verify) | Not typical (to verify) | Common (to verify) | Not built |
| Explains a decision | Varies (to verify) | Varies (to verify) | Varies (to verify) | Block reason per file; incident narrative and counterfactuals |

SentinelTrace has no measured real-CERT detection results. Do not compare
detection quality.

## 9. What is not built / next

- USB blocking. It needs enforcement inside the endpoint agent.
- Hash checks for files over 25 MB on the portal page.
- Warn and justify steps.
- Content inspection. A changed or archived secret file beats the hash.
- Coverage of other exits: other mail servers, browsers without the extension,
  other apps, encrypted DNS that skips the resolver, direct IP connections,
  printing, photos of the screen.
- A way to manage the secret-file list other than editing YAML.
- Lane state that survives an API restart.
- Server-side proof of which exit sent an event.
