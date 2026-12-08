"""SpamGuard dashboard. Run from the project folder:  uvicorn dashboard.main:app
Then open http://127.0.0.1:8000"""
import secrets
import threading
from email.utils import parseaddr, parsedate_to_datetime
from pathlib import Path

from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException, Request
from fastapi.templating import Jinja2Templates
from googleapiclient.errors import HttpError
from pydantic import BaseModel

from gmail_client import batch_modify, call, get_service, list_message_ids

ACCOUNT, SPAM = "personal", "spammail"
ALLOWLIST = Path(__file__).resolve().parent.parent / "allowlist.txt"
app = FastAPI()
templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))
CSRF = secrets.token_urlsafe(16)
svc = get_service(ACCOUNT)
LOCK = threading.Lock()  # the Gmail client must not be used by two threads at once
STATUS = {"running": False, "done": 0, "total": 0, "error": ""}
FAST = None  # None = not tested yet, True = bulk trash works, False = trash one by one


class Ids(BaseModel):
    ids: list[str]


class Query(BaseModel):
    q: str = ""


def guard(x_csrf: str = Header("")):
    if not secrets.compare_digest(x_csrf, CSRF):
        raise HTTPException(403, "Bad token. Reload the page.")


def label_id():
    for lb in call(svc.users().labels().list(userId="me"), 1).get("labels", []):
        if lb["name"].lower() == SPAM:
            return lb["id"]


def summary(msg_id):
    m = call(svc.users().messages().get(userId="me", id=msg_id, format="metadata",
             metadataHeaders=["From", "Subject", "Date"]), 20)
    h = {x["name"].lower(): x["value"] for x in m["payload"]["headers"]}
    try:
        date = parsedate_to_datetime(h.get("date", "")).strftime("%d %b %Y")
    except (TypeError, ValueError):
        date = ""
    return {"id": msg_id, "from": h.get("from", ""), "date": date,
            "subject": h.get("subject", "(no subject)")}


def trash(ids):
    """Move emails to Trash. Tries Gmail's bulk method first and checks it worked."""
    global FAST
    if FAST is None and ids:
        batch_modify(svc, ids[:1], add=["TRASH"])
        got = call(svc.users().messages().get(userId="me", id=ids[0], format="minimal"), 5)
        FAST = "TRASH" in got.get("labelIds", [])
        if FAST:
            ids = ids[1:]
    if FAST:
        batch_modify(svc, ids, add=["TRASH"])
    else:
        for i in ids:
            call(svc.users().messages().trash(userId="me", id=i), 20)


def trash_job(q):
    try:
        with LOCK:
            ids = list_message_ids(svc, f"label:{SPAM} {q}".strip(), 100000)
        STATUS["total"] = len(ids)
        for s in range(0, len(ids), 200):
            with LOCK:
                trash(ids[s:s + 200])
            STATUS["done"] = min(s + 200, len(ids))
    except Exception as err:
        STATUS["error"] = str(err)[:200]
    finally:
        STATUS["running"] = False


@app.get("/")
def index(request: Request):
    return templates.TemplateResponse(request, "index.html", {"csrf": CSRF, "label": SPAM})


@app.get("/api/list", dependencies=[Depends(guard)])
def api_list(q: str = "", page_token: str = ""):
    emails = []
    with LOCK:
        lid = label_id()
        if not lid:
            return {"missing": True, "emails": [], "next": "", "total": 0}
        resp = call(svc.users().messages().list(
            userId="me", q=f"label:{SPAM} {q}".strip(), maxResults=50,
            pageToken=page_token or None), 5)
        total = resp.get("resultSizeEstimate", 0)
        if not q:
            total = call(svc.users().labels().get(userId="me", id=lid), 1).get("messagesTotal", total)
        for m in resp.get("messages", []):
            try:
                emails.append(summary(m["id"]))
            except HttpError:
                pass
    return {"emails": emails, "next": resp.get("nextPageToken", ""), "total": total}


@app.post("/api/trash", dependencies=[Depends(guard)])
def api_trash(body: Ids):
    with LOCK:
        trash(body.ids)
    return {"ok": True}


@app.post("/api/trash-all", dependencies=[Depends(guard)])
def api_trash_all(body: Query, background: BackgroundTasks):
    if STATUS["running"]:
        raise HTTPException(409, "A bulk job is already running.")
    STATUS.update(running=True, done=0, total=0, error="")
    background.add_task(trash_job, body.q)
    return {"ok": True}


@app.post("/api/restore", dependencies=[Depends(guard)])
def api_restore(body: Ids):
    senders = set()
    with LOCK:
        lid = label_id()
        for i in body.ids:
            try:
                senders.add(parseaddr(summary(i)["from"])[1].lower())
            except HttpError:
                pass
        batch_modify(svc, body.ids, add=["INBOX"], remove=[lid] if lid else [])
    known = {l.strip().lower() for l in ALLOWLIST.read_text().splitlines()} if ALLOWLIST.exists() else set()
    new = sorted(s for s in senders if s and s not in known)
    if new:
        with open(ALLOWLIST, "a") as f:
            f.write("\n".join(new) + "\n")
    return {"ok": True, "allowlisted": len(new)}


@app.get("/api/status", dependencies=[Depends(guard)])
def api_status():
    return STATUS
