"""Has everyone behind this pull request signed the contributor license agreement (CLA.md)? .github/workflows/cla.yml runs it.

Who has to have signed: the person who opened the pull request, and everyone else who wrote a commit in it.
- The opener always, because it's the one name GitHub vouches for. A commit's author is only a name and an email
  that whoever made the commit wrote there.
- An AI agent can't sign, nor can a commit whose email belongs to no GitHub account. The opener answers for those:
  the agreement is about what you submit (CLA.md, 5).

The answer is the commit status "cla" on the pull request's last commit. A signature is a comment with exactly SENTENCE,
and is kept in signatures/cla.json on the cla-signatures branch. Standard library only, and it never reads or runs the
pull request's code."""
import base64, json, os, sys, urllib.error, urllib.request

SENTENCE = "I have read the CLA Document and I hereby sign the CLA"
MAINTAINERS = {"aviyam181199", "Hedingber"}   # allowed without signing
AGENTS = {"claude"}                           # AI agents whose commits GitHub shows as a user's (a bot's are known by their type)
BRANCH, FILE = "cla-signatures", "signatures/cla.json"
MARK = "<!-- cla -->"                         # finds our own comment again


class GitHub:
    def __init__(self, repo, token, api="https://api.github.com"):
        self.base, self.token = f"{api}/repos/{repo}", token

    def __call__(self, method, path, body=None):
        req = urllib.request.Request(self.base + path, method=method, data=None if body is None else json.dumps(body).encode(),
                                     headers={"Authorization": f"Bearer {self.token}", "Accept": "application/vnd.github+json"})
        with urllib.request.urlopen(req, timeout=30) as r: return json.load(r)

    def all(self, path):
        out, page = [], 1
        while True:
            got = self("GET", f"{path}?per_page=100&page={page}"); out += got; page += 1
            if len(got) < 100: return out


def signers(pr, commits):
    """{id: login} of those who have to have signed."""
    bot = lambda u: u.get("type") == "Bot"   # an app: it opens one here only if we installed it
    people = [] if bot(pr["user"]) else [pr["user"]]
    people += [c["author"] for c in commits if c.get("author") and not bot(c["author"]) and c["author"]["login"] not in AGENTS]
    return {u["id"]: u["login"] for u in people if u["login"] not in MAINTAINERS}


def signatures(gh):
    f = gh("GET", f"/contents/{FILE}?ref={BRANCH}")
    return json.loads(base64.b64decode(f["content"])), f["sha"]


def record(gh, new):
    """Adds the signatures. Two pull requests can be signed at once, so a write that lost the race reads the file again."""
    for last in (False, False, True):
        data, sha = signatures(gh); have = {s["id"] for s in data["signedContributors"]}
        add = [s for s in new if s["id"] not in have]
        if not add: return
        data["signedContributors"] += add
        try:
            return gh("PUT", f"/contents/{FILE}", {
                "message": "Signed the CLA: " + ", ".join(s["name"] for s in add), "branch": BRANCH, "sha": sha,
                "content": base64.b64encode((json.dumps(data, indent=2) + "\n").encode()).decode()})
        except urllib.error.HTTPError as e:
            if last or e.code != 409: raise


def ask(cla, missing):
    return (f"{MARK}\nThank you for your contribution! Before we can merge it, {', '.join('@' + n for n in missing)} "
            f"{'needs' if len(missing) == 1 else 'need'} to sign our [Contributor License Agreement]({cla}), once for all "
            "contributions. If an AI agent wrote commits here, the person who opened the pull request signs for them.\n\n"
            f"To sign, reply with exactly this:\n\n```\n{SENTENCE}\n```\n\n<sub>Comment `recheck` to check again.</sub>")


def check(gh, number, cla):
    """Sets the status. Returns the logins that still have to sign."""
    pr = gh("GET", f"/pulls/{number}")
    need = signers(pr, gh.all(f"/pulls/{number}/commits"))
    missing, ours = {}, None
    if need:
        signed = {s["id"] for s in signatures(gh)[0]["signedContributors"]}
        missing = {i: n for i, n in need.items() if i not in signed}
    comments = gh.all(f"/issues/{number}/comments")
    new = {}
    for c in comments:
        user = c.get("user") or {}   # none: the account was deleted
        if user.get("type") == "Bot" and (c["body"] or "").startswith(MARK): ours = c
        if user.get("id") in missing and (c["body"] or "").strip() == SENTENCE:
            new.setdefault(user["id"], {"name": user["login"], "id": user["id"], "comment_id": c["id"],
                                        "created_at": c["created_at"], "repoId": pr["base"]["repo"]["id"], "pullRequestNo": number})
    if new: record(gh, list(new.values()))
    left = [n for i, n in missing.items() if i not in new]
    body = ask(cla, left) if left else f"{MARK}\nEveryone has signed the [Contributor License Agreement]({cla}). Thank you!"
    if ours is None:
        if left: gh("POST", f"/issues/{number}/comments", {"body": body})
    elif ours["body"] != body: gh("PATCH", f"/issues/comments/{ours['id']}", {"body": body})
    gh("POST", f"/statuses/{pr['head']['sha']}", {
        "context": "cla", "target_url": cla, "state": "failure" if left else "success",
        "description": (f"Has to sign the CLA: {', '.join(left)}" if left else "Everyone has signed the CLA, or doesn't need to")[:140]})
    return left


if __name__ == "__main__":
    repo = os.environ["GITHUB_REPOSITORY"]
    left = check(GitHub(repo, os.environ["GITHUB_TOKEN"]), int(sys.argv[1]), f"https://github.com/{repo}/blob/main/CLA.md")
    print("Has to sign the CLA: " + ", ".join(left) if left else "Everyone has signed the CLA, or doesn't need to")

