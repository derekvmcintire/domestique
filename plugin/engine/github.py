"""GitHub REST via the user's authenticated gh CLI."""
import json
import subprocess

from .project import command, optional, require
from .queue import Markdown, github_queue, same_repo

BEGIN = "<!-- domestique:begin -->"
END = "<!-- domestique:end -->"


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

    def api(self, path="", *args):
        return command(self.root, "gh", "api", "--hostname", "github.com",
                       f"repos/{self.repo}{path}", *args)

    def pages(self, path):
        pages = json.loads(self.api(path, "--paginate", "--slurp"))
        return [item for page in pages for item in page]

    def landed(self, sha):
        base = "refs/remotes/origin/" + self.cfg["base"]
        return optional(self.root, "merge-base", sha, base) == sha

    def snapshot(self):
        info = json.loads(self.api())
        require(info["full_name"].lower() == self.repo.lower()
                and info["default_branch"] == self.cfg["base"], "Repository or default branch changed")
        return github_queue(Markdown(self.root, self.cfg).snapshot(), self.cfg,
                            self.pages("/issues?state=all&per_page=100"),
                            self.pages("/pulls?state=all&per_page=100"), self.landed)

    def lookup(self, branch):
        owner = self.repo.split("/")[0]
        prs = [p for p in self.pages(f"/pulls?state=all&head={owner}:{branch}&per_page=100")
               if p["head"]["ref"] == branch and same_repo(p, self.cfg)]
        if not prs:
            return None
        require(len(prs) == 1 and prs[0]["state"] == "open" and prs[0]["draft"]
                and prs[0]["base"]["ref"] == self.cfg["base"], "Conflicting, closed or ready PR")
        return prs[0]

    def publish(self, branch, sha, title, body):
        prior = self.lookup(branch)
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
                         "-F", "draft=true", "-f", "title=" + title, "-f", "body=" + updated)
            except (ValueError, subprocess.TimeoutExpired):
                if not self.lookup(branch):
                    raise
        pr = self.lookup(branch)
        require(pr and pr["head"]["sha"] == sha and body in (pr.get("body") or ""),
                "Draft could not be verified, preserve workspace")
        return pr["html_url"]
