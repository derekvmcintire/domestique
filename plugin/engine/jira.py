"""Read Jira Cloud tickets for a local project without modifying the Jira site."""
import json
import netrc
import re
from base64 import b64encode
from collections import deque
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .project import JIRA_ORDER, require
from .queue import KEY, Ticket, graph


class JiraError(ValueError):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Keep the site's credentials on the configured host.
        return None


def rich_text(node):
    if isinstance(node, str):
        return node
    if not isinstance(node, dict):
        return ""
    kind = node.get("type")
    if kind == "hardBreak":
        return "\n"
    if kind == "text":
        text = node.get("text", "")
        for mark in node.get("marks", []):
            if mark.get("type") == "link":
                text += f' ({mark.get("attrs", {}).get("href", "")})'
        return text
    if kind == "inlineCard":
        return node.get("attrs", {}).get("url", "")
    text = "".join(rich_text(child) for child in node.get("content", []))
    return text + "\n" if kind in ("paragraph", "heading", "listItem", "codeBlock") else text


class Jira:
    def __init__(self, cfg):
        self.cfg = cfg["jira"]
        self.site = self.cfg["site"]
        self.fields = ["summary", "description", "status", "assignee", "labels", "issuelinks"]
        if "acceptance_field" in self.cfg:
            self.fields.append(self.cfg["acceptance_field"])
        self.manual = {label.casefold() for label in cfg["manual_labels"]}
        self.blocked = {label.casefold() for label in cfg["blocked_labels"]}
        self.opener = build_opener(NoRedirect())

    def authorization(self):
        host = urlsplit(self.site).netloc
        try:
            entry = netrc.netrc().hosts.get(host)
        except FileNotFoundError:
            entry = None
        except (OSError, netrc.NetrcParseError):
            raise ValueError("Cannot read Jira credentials from the private .netrc") from None
        if not entry or not entry[0] or not entry[2]:
            raise ValueError(f"Missing Jira email and API token for {host} in .netrc")
        email, _, token = entry
        return "Basic " + b64encode(f"{email}:{token}".encode("utf-8")).decode("ascii")

    def api(self, endpoint, **params):
        url = self.site + "/rest/api/3/" + endpoint
        if params:
            url += "?" + urlencode(params)
        request = Request(url, headers={"Accept": "application/json",
                                        "Authorization": self.authorization()})
        try:
            with self.opener.open(request, timeout=30) as response:
                return json.load(response)
        except HTTPError as error:
            error.close()
            messages = {400: "Jira rejected the configured request",
                        401: "Jira authentication failed",
                        403: "Jira permission denied",
                        404: "Jira resource is missing or inaccessible",
                        429: "Jira rate limit reached. Retry later"}
            raise JiraError(error.code, messages.get(error.code, f"Jira returned HTTP {error.code}")) from None
        except (OSError, HTTPException):
            raise ValueError("Jira service is unavailable or the read was interrupted") from None
        except ValueError:
            raise ValueError("Jira returned an unreadable response") from None

    def check_scope(self):
        if "project" in self.cfg:
            permissions = self.api("mypermissions", projectKey=self.cfg["project"],
                                   permissions="BROWSE_PROJECTS")["permissions"]
            require(permissions["BROWSE_PROJECTS"]["havePermission"],
                    "Jira account cannot browse the configured project")
            self.api("project/" + self.cfg["project"])
        else:
            self.api("filter/" + self.cfg["filter"])
        statuses = {status["id"] for status in self.api("status")}
        configured = set(self.cfg["ready_statuses"]) | set(self.cfg["accepted_statuses"])
        require(configured <= statuses, "Jira configured statuses are missing or inaccessible")
        field = self.cfg.get("acceptance_field")
        if field:
            require(any(item["id"] == field for item in self.api("field")),
                    "Jira acceptance field is missing or inaccessible")

    def search(self):
        scope = "project" if "project" in self.cfg else "filter"
        order = JIRA_ORDER[self.cfg["order"]]
        params = {"jql": f"{scope} = {self.cfg[scope]} ORDER BY {order}, key ASC",
                  "fields": ",".join(self.fields), "maxResults": "50"}
        tokens: set[str] = set()
        while True:
            result = self.api("search/jql", **params)
            issues = result.get("issues")
            require(isinstance(issues, list), "Jira search omitted its issue results")
            yield from issues
            token = result.get("nextPageToken")
            if result.get("isLast") is True:
                require(not token, "Jira search returned conflicting pagination state")
                return
            require(isinstance(token, str) and token and token not in tokens,
                    "Jira search returned incomplete pagination")
            tokens.add(token)
            params["nextPageToken"] = token

    def issue(self, key):
        require(re.fullmatch(KEY, key), "Use a Jira issue key such as DEMO-1")
        issue = self.api("issue/" + key, fields=",".join(self.fields))
        require(issue.get("key") == key, "Jira issue key changed. Reconcile the issue link")
        return issue

    def ticket(self, issue, *, automatic):
        key, fields = issue["key"], issue["fields"]
        require(re.fullmatch(KEY, key), "Jira returned an invalid issue key")
        links = fields.get("issuelinks")
        require(isinstance(links, list), f"Jira omitted dependency links for {key}")
        direction = self.cfg["dependency_direction"]
        other = "outwardIssue" if direction == "inwardIssue" else "inwardIssue"
        after = []
        for link in links:
            if link["type"]["id"] != self.cfg["dependency_type"]:
                continue
            require((direction in link) != (other in link), f"Ambiguous Jira dependency for {key}")
            if direction in link:
                dependency = (link[direction] or {}).get("key", "")
                require(re.fullmatch(KEY, dependency), f"Jira omitted a dependency key for {key}")
                after.append(dependency)
        labels = {label.casefold() for label in fields["labels"]}
        status = fields["status"]["id"]
        manual = bool(labels & self.manual)
        accepted = status in self.cfg["accepted_statuses"]
        done = accepted and (not manual or "verified" in labels)
        reason = ""
        if accepted and not done:
            reason = "accepted without human verification"
        elif not done and (fields["assignee"] is not None or labels & self.blocked):
            reason = "blocked or assigned"
        elif not done and status not in self.cfg["ready_statuses"]:
            reason = "Jira status outside ready states"
        details = rich_text(fields.get("description")).strip()
        criteria = rich_text(fields.get(self.cfg.get("acceptance_field", ""))).strip()
        if criteria:
            details = f"{details}\n\n## Acceptance\n{criteria}".strip()
        return Ticket(key, fields["summary"], list(dict.fromkeys(after)), manual=manual, done=done,
                      reason=reason, details=details, automatic=automatic,
                      url=f"{self.site}/browse/{key}")

    def snapshot(self, keys=()):
        require(all(re.fullmatch(KEY, key) for key in keys), "Use Jira issue keys such as DEMO-1")
        account = self.api("myself")
        require(account.get("accountId") and account.get("active") is True,
                "Jira authentication did not identify an active account")
        link_type = self.api("issueLinkType/" + self.cfg["dependency_type"])
        require(link_type.get("id") == self.cfg["dependency_type"], "Jira dependency type changed")
        if not keys:
            self.check_scope()
        items = (self.issue(key) for key in dict.fromkeys(keys)) if keys else self.search()
        tickets: dict[str, Ticket] = {}
        for item in items:
            ticket = self.ticket(item, automatic=True)
            require(ticket.key not in tickets, f"Duplicate Jira issue {ticket.key}. Retry the queue read")
            tickets[ticket.key] = ticket
        pending = deque(dependency for ticket in tickets.values() for dependency in ticket.after)
        checked = set(keys)
        while pending:
            key = pending.popleft()
            if key in checked:
                continue
            checked.add(key)
            try:
                item = self.issue(key)
            except JiraError as error:
                if error.status not in (403, 404):
                    raise
                tickets[key] = Ticket(key, "Inaccessible Jira prerequisite", automatic=False,
                                      reason="Jira prerequisite missing or inaccessible")
                continue
            ticket = self.ticket(item, automatic=key in tickets)
            tickets[key] = ticket
            pending.extend(ticket.after)
        return graph(tickets)
