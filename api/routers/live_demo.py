"""Live-injection demo (api/live_demo.py). Any authenticated account may call
this - it's a staged demo mechanism against a small dedicated synthetic
dataset (data/demo_live/), not a governance-sensitive action, so it needs no
elevated role the way suppression activation does.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from api.deps import get_current_account, get_db
from api.live_demo import (
    ACTIONS, DEMO_USER_ID, SEVERITIES, UnknownDemoAction, inject_and_rescore, reset_demo_events, roster,
)
from api.live_demo_console import CONSOLE_HTML
from api.schemas.live_demo import LiveDemoInjectRequest, LiveDemoInjectResponse

router = APIRouter(prefix="/live-demo", tags=["live-demo"])

# The console page must be reachable with NO session cookie yet - it's the
# page someone opens to log in from a browser that has never talked to this
# API before. Every other route below still requires a real session, via a
# router-level dependency scoped to just those routes (APIRouter itself has
# no per-route dependency removal, so this one is registered on a
# sub-router instead of the top-level one).
_auth_router = APIRouter(dependencies=[Depends(get_current_account)])


def _employee_for(account, requested: str) -> str:
    """A signed-in account that has an entry in config/demo_employees.yaml always
    reports as that employee, whatever the page link says."""
    import yaml
    from pathlib import Path
    path = Path(__file__).resolve().parents[2] / "config" / "demo_employees.yaml"
    mapping = yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else {}
    return str((mapping or {}).get(account.username) or requested)


@router.get("/laptop", response_class=HTMLResponse, include_in_schema=False)
def laptop() -> HTMLResponse:
    from api.live_demo_laptop import LAPTOP_HTML
    return HTMLResponse(LAPTOP_HTML, headers={"Cache-Control": "no-store"})


@router.get("/console", response_class=HTMLResponse, include_in_schema=False)
def console() -> HTMLResponse:
    # no-store: the page is edited between demos; a cached copy would show the old console.
    return HTMLResponse(CONSOLE_HTML, headers={"Cache-Control": "no-store"})


@_auth_router.get("/actions")
def list_actions() -> dict[str, list[str]]:
    return {"actions": sorted(ACTIONS)}


@_auth_router.get("/users")
def list_users() -> dict:
    return {"default": DEMO_USER_ID, "severities": sorted(SEVERITIES), "users": roster()}


@_auth_router.post("/inject", response_model=LiveDemoInjectResponse)
def inject(payload: LiveDemoInjectRequest, db: Session = Depends(get_db)) -> LiveDemoInjectResponse:
    actions, scenario = payload.actions, payload.scenario
    if payload.severity:
        if payload.severity not in SEVERITIES:
            raise HTTPException(status_code=400, detail=f"severity must be one of {sorted(SEVERITIES)}")
        actions = SEVERITIES[payload.severity]
        scenario = actions is None
    if not scenario and not actions:
        raise HTTPException(status_code=400, detail="pass a severity, scenario=true, or a non-empty actions list")
    try:
        result = inject_and_rescore(actions, scenario, db, continue_attack=payload.continue_attack,
                                    user_id=payload.user_id or DEMO_USER_ID)
    except UnknownDemoAction as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return LiveDemoInjectResponse(**result)


@_auth_router.post("/endpoint-events")
def endpoint_events(payload: dict, db: Session = Depends(get_db),
                    account=Depends(get_current_account)) -> dict:
    """Real events from a laptop agent (agent/endpoint_agent.py): USB plugged /
    removed and files copied to it. Scored by the same engine as the demo attacks."""
    from api.live_demo_endpoint import BadEndpointEvent, ingest
    try:
        return ingest(list(payload.get("events") or []),
                      _employee_for(account, str(payload.get("user_id") or DEMO_USER_ID)),
                      str(payload.get("pc_role") or "foreign"), db, account=account.username)
    except (BadEndpointEvent, UnknownDemoAction) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@_auth_router.get("/endpoint-status")
def endpoint_status(user_id: str = DEMO_USER_ID, account=Depends(get_current_account)) -> dict:
    """Employee-page data: the agent's reported activity and the live verdict."""
    from api.live_demo_endpoint import status
    try:
        return status(_employee_for(account, user_id))
    except UnknownDemoAction as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@_auth_router.get("/endpoint-sources")
def endpoint_sources(user_id: str = DEMO_USER_ID, account=Depends(get_current_account)) -> dict:
    """Which accounts reported live endpoint activity for an employee."""
    from api.live_demo_endpoint import sources
    try:
        return sources(_employee_for(account, user_id))
    except UnknownDemoAction as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@_auth_router.get("/endpoint-devices")
def endpoint_devices() -> dict:
    """USB devices connected to this machine right now (for the employee portal's Share menu)."""
    from api.live_demo_endpoint import connected_devices
    return {"devices": connected_devices()}


@_auth_router.post("/endpoint-devices")
def report_endpoint_devices(payload: dict) -> dict:
    """The laptop agent reports the USB devices it sees, so a hosted server can list them."""
    from api.live_demo_endpoint import connected_devices, report_agent_devices
    report_agent_devices(list(payload.get("devices") or []))
    return {"devices": connected_devices()}


@_auth_router.get("/lane")
def lane(user_id: str = DEMO_USER_ID) -> dict:
    """An employee's current live triage lane. The mail gateway and DNS filter read this
    to tighten (never loosen) their policy for risky users."""
    from api.live_demo_endpoint import current_lane
    try:
        return current_lane(user_id)
    except UnknownDemoAction as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@_auth_router.post("/check-files")
def check_files(payload: dict, db: Session = Depends(get_db),
                account=Depends(get_current_account)) -> dict:
    """Allow/block per file, from names + SHA-256 hashes only (never contents). Used by the
    browser extension before a file leaves the browser."""
    from engine.protect import load_policy
    files = payload.get("files")
    if not isinstance(files, list) or not files or len(files) > 200:
        raise HTTPException(status_code=400, detail="files must be a list of 1-200 {name, sha256} objects")
    policy = load_policy()
    out = []
    for f in files:
        if not isinstance(f, dict) or not isinstance(f.get("name"), str) or not f["name"]:
            raise HTTPException(status_code=400, detail="each file needs a name")
        h = f.get("sha256")
        out.append(policy.decide(f["name"], h if isinstance(h, str) else None).as_dict())
    from api import block_alerts
    block_alerts.record(db, account=account.username, user_id=_employee_for(account, DEMO_USER_ID),
                        via="extension", names=[d["name"] for d in out if not d["allow"]],
                        site=str(payload.get("site") or ""))
    return {"decisions": out}


@_auth_router.get("/alerts")
def alerts(db: Session = Depends(get_db)) -> dict:
    """Recent blocked secret-file attempts, newest first, for the admin portal."""
    from api import block_alerts
    return {"alerts": block_alerts.recent(db)}


@_auth_router.get("/protected-hashes")
def protected_hashes() -> dict:
    """The registered secret-file hashes and name patterns, so the browser extension can keep
    blocking secret files even if this API is unreachable. Hashes and patterns only."""
    from engine.protect import load_policy
    policy = load_policy()
    return {"hashes": sorted(policy.hashes), "name_patterns": list(policy.name_patterns)}


@_auth_router.post("/reset", status_code=204)
def reset(db: Session = Depends(get_db)) -> None:
    reset_demo_events(db)


router.include_router(_auth_router)
