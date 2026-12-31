"""GitHub REST and GraphQL via the user's authenticated gh CLI."""
import json
import subprocess

from .project import PROJECT_URL, command, optional, require
from .queue import Markdown, github_queue, project_queue, same_repo

BEGIN = "<!-- domestique:begin -->"
END = "<!-- domestique:end -->"
PROJECT_QUERY = """
query($owner: String!, $number: Int!, $endCursor: String) {
  owner: OWNER_KIND(login: $owner) {
    projectV2(number: $number) {
      closed
      status: field(name: "Status") {
        ... on ProjectV2SingleSelectField { options { name } }
      }
      priority: field(name: "Priority") {
        ... on ProjectV2SingleSelectField { options { id } }
      }
      items(first: 100, after: $endCursor) {
        pageInfo { hasNextPage endCursor }
        nodes {
          isArchived
          content { ... on Issue { number repository { nameWithOwner } } }
          status: fieldValueByName(name: "Status") {
            ... on ProjectV2ItemFieldSingleSelectValue { name }
          }
          priority: fieldValueByName(name: "Priority") {
            ... on ProjectV2ItemFieldSingleSelectValue { optionId }
          }
        }
      }
    }
  }
}
"""


def update_body(previous, evidence):
    require(BEGIN not in evidence and END not in evidence, "Reserved PR markers in evidence")
    block = f"{BEGIN}\n{evidence}\n{END}"
    if BEGIN not in previous and END not in previous:
        return (previous + "\n\n" + block).strip()
    require(previous.count(BEGIN) == previous.count(END) == 1 and previous.index(BEGIN) < previous.index(END),
            "Ambiguous PR markers. Inspect before replacing")
    return previous.split(BEGIN)[0] + block + previous.split(END)[1]


class GitHub:
    def __init__(self, root, cfg):
        self.root = root
        self.cfg = cfg
        self.repo = cfg["repository"]
        self.pull_states: dict[str, str] = {}

    def api(self, path="", *args):
        return command(self.root, "gh", "api", "--hostname", "github.com",
                       f"repos/{self.repo}{path}", *args)

    def pages(self, path):
        pages = json.loads(self.api(path, "--paginate", "--slurp"))
        return [item for page in pages for item in page]

    def landed(self, sha):
        base = "refs/remotes/origin/" + self.cfg["base"]
        return optional(self.root, "merge-base", sha, base) == sha

    def check_repository(self):
        info = json.loads(self.api())
        require(info["full_name"].lower() == self.repo.lower()
                and info["default_branch"] == self.cfg["base"], "Repository or default branch changed")

    def snapshot(self):
        self.check_repository()
        backlog = Markdown(self.root, self.cfg).snapshot()
        issues = self.pages("/issues?state=all&per_page=100")
        pulls = self.pages("/pulls?state=all&per_page=100")
        tickets = github_queue(backlog, self.cfg, issues, pulls, self.landed)
        states = {}
        for pull in pulls:
            url = pull.get("html_url")
            if not url:
                continue
            if pull.get("merged_at"):
                states[url] = "merged"
            elif pull.get("state") == "open":
                states[url] = "open"
            elif pull.get("state") == "closed" and "merged_at" in pull:
                states[url] = "closed_unmerged"
        if "github_project" in self.cfg:
            members, priorities = self.project_items()
            tickets = project_queue(tickets, members, priorities)
        self.pull_states = states
        return tickets

    def project_items(self):
        url = self.cfg["github_project"]
        match = PROJECT_URL.fullmatch(url)
        if match is None:
            raise ValueError("Use a GitHub Project URL ending in /projects/NUMBER")
        kind, owner, project_number = match.groups()
        owner_kind = "user" if kind == "users" else "organization"
        query = PROJECT_QUERY.replace("OWNER_KIND", owner_kind)
        pages = json.loads(command(self.root, "gh", "api", "graphql", "--hostname", "github.com",
                                   "--paginate", "--slurp", "-f", "query=" + query,
                                   "-f", "owner=" + owner, "-F", "number=" + project_number))
        require(pages, f"No GitHub Project response for {url}")
        members = {}
        priorities = None
        has_next_page = True
        for page in pages:
            require(not page.get("errors"), f"Could not read the complete GitHub Project at {url}")
            project = ((page.get("data") or {}).get("owner") or {}).get("projectV2")
            if not project or project["closed"]:
                raise ValueError(f"Expected an accessible, open GitHub Project at {url}")
            statuses = (project["status"] or {}).get("options", [])
            require(any(status["name"] == "Todo" for status in statuses),
                    "GitHub Project needs a single-select Status field with a Todo option")
            priority_options = (project["priority"] or {}).get("options")
            if priority_options is None:
                raise ValueError("GitHub Project needs a single-select Priority field")
            page_priorities = [option["id"] for option in priority_options]
            require(priorities is None or priorities == page_priorities,
                    "GitHub Project Priority options changed during pagination. Retry")
            priorities = page_priorities
            items = project["items"]
            has_next_page = items["pageInfo"]["hasNextPage"]
            for item in items["nodes"]:
                content = item["content"] or {}
                repository = content.get("repository", {}).get("nameWithOwner", "")
                if item["isArchived"] or repository.lower() != self.repo.lower():
                    continue
                number = content["number"]
                require(number not in members, "GitHub Project items changed during pagination. Retry")
                members[number] = ((item["status"] or {}).get("name"),
                                   (item["priority"] or {}).get("optionId"))
        require(not has_next_page, "Incomplete GitHub Project pagination")
        return members, priorities

    def for_base(self, base):
        """Bind PR lookup and publication to one expected target branch."""
        return GitHub(self.root, {**self.cfg, "base": base})

    def lookup(self, branch, *, draft=True):
        owner = self.repo.split("/")[0]
        prs = [p for p in self.pages(f"/pulls?state=all&head={owner}:{branch}&per_page=100")
               if p["head"]["ref"] == branch and same_repo(p, self.cfg)]
        if not prs:
            return None
        require(len(prs) == 1 and prs[0]["state"] == "open" and (draft is None or prs[0]["draft"] is draft)
                and prs[0]["base"]["ref"] == self.cfg["base"], "Conflicting PR state, delivery mode or base branch")
        return prs[0]

    def publish(self, branch, sha, title, body, *, draft=True, expected_pr=None):
        prior = self.lookup(branch, draft=draft)
        require(not expected_pr or (prior and prior["html_url"] == expected_pr),
                "Expected PR changed or disappeared after push. Preserve workspace and reconcile")
        if prior:
            require(prior["head"]["sha"] == sha, "PR head has not reached the pushed SHA")
            previous = prior.get("body") or ""
            updated = update_body(previous, body)
            if updated != previous:
                self.api(f"/pulls/{prior['number']}", "-X", "PATCH", "-f",
                         "body=" + updated)
        else:
            updated = update_body("", body)
            try:
                self.api("/pulls", "-f", "head=" + branch, "-f", "base=" + self.cfg["base"],
                         "-F", "draft=true" if draft else "draft=false",
                         "-f", "title=" + title, "-f", "body=" + updated)
            except (ValueError, subprocess.TimeoutExpired):
                if not self.lookup(branch, draft=draft):
                    raise
        pr = self.lookup(branch, draft=draft)
        require(pr and (not expected_pr or pr["html_url"] == expected_pr)
                and pr["head"]["sha"] == sha and body in (pr.get("body") or ""),
                "PR could not be verified, preserve workspace")
        return pr["html_url"]
