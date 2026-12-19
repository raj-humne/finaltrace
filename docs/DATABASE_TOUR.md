# Database tour (for judges)

SentinelTrace stores everything in one PostgreSQL database hosted on Supabase.
The app connects through the single setting `SENTINEL_DB`. Nothing else is
stored anywhere, so what the judges see in Supabase is exactly what the
dashboard shows.

## Where to look
Supabase dashboard, then your project:
- **Table Editor** (left menu): click a table, see rows. Best for "show me the data".
- **SQL Editor** (left menu): paste a query from the section below, press Run.
- **Database, then Schema Visualizer**: draws every table and how they link. Best for "show me the design".

## The four groups of tables
| Group | Tables | What they hold |
|---|---|---|
| 1. Raw activity | `events`, `users`, `user_org` | Every logon, USB, file copy and web visit, and who the people are (role, department). |
| 2. What the engine worked out | `user_day_features`, `behavioral_baselines`, `user_day_scores`, `signals` | Per person per day measurements, each person's normal behavior, the daily risk score, and each rule or ML signal that fired. |
| 3. Incidents | `incidents`, `incident_events`, `incident_edges`, `narratives`, `attributions`, `campaigns` | The grouped incident, the events inside it, the links between them, the plain-language headline, and how many risk points each signal added. |
| 4. Analyst side and security | `reviews`, `analyst_feedback`, `suppressions`, `incident_verification_tokens`, `accounts`, `sessions`, `audit_log` | Analyst verdicts and false-positive feedback, verification tokens, logins, active sessions, and a log of every action. |

Passwords are never stored. `accounts.password_hash` holds an Argon2id hash.

## Story to tell (about 2 minutes)
1. **Raw data.** Open `events`. "Each row is one thing an employee did: logon, USB, file copy, web visit."
2. **Engine output.** Open `signals`. "These are the suspicious patterns the engine found, with a kill-chain stage."
3. **Incident.** Open `incidents`, sort by `risk` descending. "Related events are grouped into one incident with a risk and a confidence."
4. **Explanation.** Open `narratives`. "The headline here is what the analyst reads on the dashboard."
5. **Proof.** Send a file from the employee page. Refresh `events`. A new row appears, then a new incident.

## Ready-made queries (SQL Editor)
Top incidents:
```sql
select incident_id, user_id, round(risk::numeric,1) as risk, confidence, triage_lane
from incidents order by risk desc limit 10;
```
Plain-language reason for each top incident:
```sql
select i.incident_id, i.user_id, round(i.risk::numeric,1) as risk, n.headline
from incidents i join narratives n using (incident_id)
order by i.risk desc limit 10;
```
How many incidents per lane:
```sql
select triage_lane, count(*) from incidents group by triage_lane order by 2 desc;
```
Which rules fire most:
```sql
select rule_id, category, killchain_stage, count(*) from signals
group by 1,2,3 order by 4 desc limit 10;
```
Latest live activity from the employee page:
```sql
select ts, user_id, source, action from events order by ts desc limit 15;
```
Proof that passwords are not stored in plain text:
```sql
select username, role, left(password_hash, 20) || '...' as stored_value from accounts;
```
