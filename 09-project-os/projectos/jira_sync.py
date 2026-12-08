"""Opt-in Jira Cloud two-way polling for linked issues, with durable three-way field reconciliation.

No issue creation or deletion is performed. Only summary, status, assignee, due date and priority are written.
Credentials are held outside the workspace. The demo never opens a network connection.
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from . import jira

FIELDS = ("summary", "status", "assignee", "duedate", "priority")
SEARCH_FIELDS = "summary,status,assignee,duedate,priority,updated"


def tenant(value):
    site = jira.site_of(str(value or "")).lower()
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*\.atlassian\.net", site):
        raise ValueError("Enter a Jira Cloud tenant such as yourteam.atlassian.net (HTTPS only).")
    return site


def credential_key(site, email):
    return "PROJECTOS_JIRA_TOKEN_" + hashlib.sha256((site + "\n" + email.lower()).encode()).hexdigest()[:20].upper()


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class JiraClient:
    def __init__(self, site, email, token):
        self.site = tenant(site)
        if not email or not token:
            raise ValueError("A Jira email and API token are required for this connection.")
        self.headers = jira._headers(email, token)
        self.headers["User-Agent"] = "Project OS Jira sync"
        self.opener = urllib.request.build_opener(NoRedirect())

    def request(self, method, path, body=None):
        data = None if body is None else json.dumps(body).encode()
        headers = dict(self.headers, **{"Content-Type": "application/json"})
        req = urllib.request.Request("https://" + self.site + path, data=data, headers=headers, method=method)
        try:
            with self.opener.open(req, timeout=10) as response:
                raw = response.read()
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403):
                raise ValueError("Jira denied access. Check the token, project permissions and field permissions.") from None
            if exc.code == 429:
                raise ValueError("Jira rate limit reached. Sync will retry on the next poll.") from None
            if exc.code == 404:
                raise ValueError("Jira issue or endpoint is unavailable. Check access and the issue key.") from None
            raise ValueError("Jira request failed (HTTP %s). Check the workflow and editable fields." % exc.code) from None
        except (OSError, ValueError):
            raise ValueError("Jira could not confirm this request. Changes remain pending; the next poll checks Jira before retrying.") from None

    def search(self, jql):
        found, page, seen = [], None, set()
        while True:
            q = {"jql": jql, "maxResults": 100, "fields": SEARCH_FIELDS}
            if page:
                q["nextPageToken"] = page
            data = self.request("GET", "/rest/api/3/search/jql?" + urllib.parse.urlencode(q))
            found.extend(data.get("issues", []))
            page = data.get("nextPageToken")
            if not page or data.get("isLast"):
                return found
            if page in seen or len(found) >= jira.MAX_ISSUES:
                raise ValueError("Jira search is too large or paging did not finish. Narrow the JQL query.")
            seen.add(page)

    def issue(self, key):
        return self.request("GET", "/rest/api/3/issue/" + urllib.parse.quote(key, safe="") + "?fields=" + SEARCH_FIELDS)

    def update(self, key, changes):
        path = "/rest/api/3/issue/" + urllib.parse.quote(key, safe="")
        fields = {k: ({"accountId": v} if k == "assignee" and v else {"name": v} if k == "priority" and v else v)
                  for k, v in changes.items() if k != "status"}
        if fields:
            self.request("PUT", path, {"fields": fields})
        if "status" in changes:
            choices = self.request("GET", path + "/transitions").get("transitions", [])
            match = [t for t in choices if t.get("to", {}).get("name") == changes["status"]]
            if len(match) != 1:
                raise ValueError("No unique available Jira transition to '%s'. Choose a status allowed by your Jira workflow." % changes["status"])
            self.request("POST", path + "/transitions", {"transition": {"id": match[0]["id"]}})


def remote_values(raw):
    f = raw.get("fields", {})
    return {"summary": f.get("summary") or raw["key"], "status": (f.get("status") or {}).get("name") or "To do",
            "assignee": (f.get("assignee") or {}).get("accountId"), "duedate": f.get("duedate") or None,
            "priority": (f.get("priority") or {}).get("name")}


def person_for(store, raw):
    account = raw.get("accountId")
    if not account:
        return None
    person = next((p for p in store.data["people"] if p.get("jira_account_id") == account), None)
    if person is None:
        pid = "jira_" + hashlib.sha256(account.encode()).hexdigest()[:16]
        person = {"id": pid, "name": raw.get("displayName") or "Jira user", "email": raw.get("emailAddress") or "",
                  "role": "Jira", "jira_account_id": account}
        store.data["people"].append(person)
    return person["id"]


def local_values(store, board, item):
    values = item["values"]
    pid = values.get("owner")
    person = next((p for p in store.data["people"] if p["id"] == pid), {})
    # A local person without a Jira account must never silently become an unassignment.
    owner = person.get("jira_account_id") if pid else None
    if pid and not owner:
        owner = "unmapped:" + pid
    return {"summary": item["name"], "status": values.get("status"), "assignee": owner,
            "duedate": values.get("due_date") or None, "priority": values.get("priority") or None}


def apply_remote(store, board, item, field, value, raw):
    if field == "summary":
        store.set_value(board["id"], item["id"], "name", value, who="Jira sync", run_rules=False, save=False)
        return
    cid = {"status": "status", "assignee": "owner", "duedate": "due_date", "priority": "priority"}[field]
    col = store.col(board, cid)
    if field == "assignee":
        value = person_for(store, raw.get("fields", {}).get("assignee") or {})
    if col.get("options") is not None and value and value not in col["options"]:
        col["options"].append(value)
    # Pulls do not fire automations that could echo changes straight back to Jira.
    store.set_value(board["id"], item["id"], cid, value, who="Jira sync", run_rules=False, save=False)


class JiraSync:
    def __init__(self, app, client_factory=JiraClient):
        self.app, self.store, self.client_factory = app, app.store, client_factory
        self.run_lock = threading.Lock()
        self.stop_event, self.wake = threading.Event(), threading.Event()
        self.thread = None

    def client(self, cfg):
        token = self.app.env.get(credential_key(cfg["site"], cfg["email"]), "")
        return self.client_factory(cfg["site"], cfg["email"], token)

    def connect(self, body):
        if self.app.demo:
            raise ValueError("Live Jira sync is disabled in the demo. Start your own workspace to connect Jira.")
        site, email = tenant(body.get("site")), str(body.get("email") or "").strip()
        jql = str(body.get("jql") or "").strip()
        if not jql or len(jql) > 4000:
            raise ValueError("Enter a JQL query (up to 4000 characters).")
        token = str(body.get("token") or "").strip()
        key = credential_key(site, email)
        token = token or self.app.env.get(key, "")
        if not token or not email:
            raise ValueError("Enter your Jira email and API token for this connection.")
        # Validate access before enabling writes or saving credentials.
        raw = self.client_factory(site, email, token).search(jql)
        from .env import save_secrets
        from .first_run import env_file
        from .config import TOOL_DIR
        save_secrets(env_file(TOOL_DIR), {key: token})
        self.app.env[key] = token
        with self.run_lock, self.store.lock:
            columns = [{"title": "Owner", "type": "person"}, {"title": "Status", "type": "status", "options": ["To do", "In progress", "Done"]},
                       {"title": "Due date", "type": "date"}, {"title": "Priority", "type": "dropdown", "options": ["Highest", "High", "Medium", "Low", "Lowest"]},
                       {"title": "Jira key", "type": "text"}]
            board, problems = self.store.create_board({"name": str(body.get("name") or "Jira live board"), "columns": columns,
                                                       "groups": [{"title": "Jira issues"}], "automations": [], "raci": [], "items": []}, source="jira_sync")
            if problems:
                raise ValueError("; ".join(problems))
            board["jira_sync"] = {"site": site, "email": email, "jql": jql, "enabled": True, "interval": 30,
                                  "last_run": None, "error": "", "issues": {}}
            for issue in raw:
                self.link_new(board, issue)
            self.store.save()
        self.wake.set()
        return {"ok": True, "board": board["id"], "detail": "Two-way Jira sync enabled. Linked issue edits are sent to Jira; polling runs every 30 seconds."}

    def link_new(self, board, raw):
        key = raw["key"]
        if key in board["jira_sync"]["issues"]:
            return
        item, errors = self.store.add_item(board["id"], remote_values(raw)["summary"], board["groups"][0]["id"], {}, run_rules=False, save=False)
        if errors:
            raise ValueError("; ".join(errors))
        item["jira_key"] = key
        item["values"]["jira_key"] = key
        for field, value in remote_values(raw).items():
            apply_remote(self.store, board, item, field, value, raw)
        board["jira_sync"]["issues"][key] = {"item": item["id"], "base": remote_values(raw), "conflicts": {}, "error": ""}

    def run(self, bid=None):
        if self.app.demo:
            return
        if not self.run_lock.acquire(blocking=False):
            return
        try:
            for board in list(self.store.data["boards"]):
                cfg = board.get("jira_sync")
                if not cfg or not cfg.get("enabled") or (bid and board["id"] != bid):
                    continue
                try:
                    client = self.client(cfg)
                    found = client.search(cfg["jql"])
                    with self.store.lock:
                        for raw in found:
                            self.link_new(board, raw)
                        self.store.save()
                    found = {r["key"]: r for r in found}
                    for key in list(cfg["issues"]):
                        if self.stop_event.is_set() or not cfg.get("enabled"):
                            break
                        try:
                            self.reconcile(board, key, client.issue(key), client)
                        except Exception as exc:
                            with self.store.lock:
                                cfg["issues"][key]["error"] = self.error_text(exc)
                                self.store.save()
                    with self.store.lock:
                        cfg["error"] = ""
                        cfg["last_run"] = self.store.now_iso()
                        self.store.save()
                    with self.store.lock:
                        self.app._scan()
                except Exception as exc:
                    with self.store.lock:
                        cfg["error"] = self.error_text(exc)
                        self.store.save()
        finally:
            self.run_lock.release()

    @staticmethod
    def error_text(exc):
        return str(exc)[:300] if isinstance(exc, ValueError) else "Sync could not complete. Pending changes are preserved; check Jira access and retry."

    def reconcile(self, board, key, raw, client):
        cfg, remote = board["jira_sync"], remote_values(raw)
        with self.store.lock:
            record = cfg["issues"][key]
            item = self.store.item(board, record["item"])
            if item is None:
                record["error"] = "Linked local item is missing. No Jira deletion was sent."
                return
            local = local_values(self.store, board, item)
            base = copy.deepcopy(record["base"])
        push = {}
        with self.store.lock:
            for field in FIELDS:
                lv, rv, bv = local[field], remote[field], base[field]
                if lv == rv:
                    record["base"][field] = rv
                    record["conflicts"].pop(field, None)
                elif lv == bv:
                    # Do not overwrite a local edit that arrived after the snapshot.
                    if local_values(self.store, board, item)[field] == lv:
                        apply_remote(self.store, board, item, field, rv, raw)
                        record["base"][field] = rv
                        record["conflicts"].pop(field, None)
                elif rv != bv:
                    record["conflicts"][field] = {"base": bv, "local": lv, "jira": rv}
                else:
                    push[field] = lv
            self.store.save()
        if push:
            # Direct issue GET before a write avoids an eventually consistent search overwriting newer Jira edits.
            latest = client.issue(key)
            current = remote_values(latest)
            with self.store.lock:
                permitted = cfg.get("enabled") and not self.stop_event.is_set() and self.store.item(board, record["item"]) is item
                send = {}
                for field, value in push.items():
                    if not permitted or local_values(self.store, board, item)[field] != value:
                        continue
                    if current[field] != base[field] and current[field] != value:
                        record["conflicts"][field] = {"base": base[field], "local": value, "jira": current[field]}
                    elif current[field] == value:
                        record["base"][field] = value
                        record["conflicts"].pop(field, None)
                    else:
                        if field == "assignee" and value and value.startswith("unmapped:"):
                            record["error"] = "This owner has no Jira account mapping. Choose a person imported from Jira or leave the owner blank."
                            continue
                        send[field] = value
                self.store.save()
            if send:
                # No blind retries for writes. The next poll reconciles confirmed remote state after any timeout.
                client.update(key, send)
                confirmed = remote_values(client.issue(key))
                with self.store.lock:
                    for field, value in send.items():
                        if confirmed[field] == value:
                            record["base"][field] = value
                            record["conflicts"].pop(field, None)
                    self.store.save()
        with self.store.lock:
            if not (isinstance(local.get("assignee"), str) and local["assignee"].startswith("unmapped:")):
                record["error"] = ""
            self.store.save()

    def control(self, bid, body):
        board = self.store.board(bid)
        if board is None or not board.get("jira_sync"):
            raise ValueError("This board is not connected to Jira sync.")
        cfg = board["jira_sync"]
        if self.app.demo:
            raise ValueError("Live Jira sync is disabled in the demo.")
        if "enabled" in body and not isinstance(body["enabled"], bool):
            raise ValueError("enabled must be true or false")
        if "enabled" in body:
            # Wait for an in-flight poll before confirming a pause.
            with self.run_lock, self.store.lock:
                cfg["enabled"] = bool(body["enabled"])
                self.store.save()
        if body.get("resolve"):
            with self.run_lock, self.store.lock:
                record = cfg["issues"].get(str(body.get("key")))
                field, choice = body.get("field"), body["resolve"]
                conflict = (record or {}).get("conflicts", {}).get(field)
                if not conflict or choice not in ("local", "jira"):
                    raise ValueError("Choose a current conflict and either local or Jira.")
                item = self.store.item(board, record["item"])
                raw = self.client(cfg).issue(body["key"])
                now = remote_values(raw)
                if choice == "jira":
                    apply_remote(self.store, board, item, field, now[field], raw)
                # A local choice rebases against the current remote value; a subsequent remote edit will conflict again.
                record["base"][field] = now[field]
                record["conflicts"].pop(field)
                self.store.save()
        self.wake.set()
        return {"ok": True}

    def start(self):
        if self.app.demo or self.thread:
            return
        def loop():
            while not self.stop_event.is_set():
                self.wake.clear()
                self.run()
                self.wake.wait(30)
        self.thread = threading.Thread(target=loop, name="projectos-jira-sync", daemon=True)
        self.thread.start()

    def stop(self):
        self.stop_event.set()
        self.wake.set()
        if self.thread:
            self.thread.join(timeout=12)
