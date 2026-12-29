"""Who has to sign the CLA (.github/cla.py), against a fake GitHub."""
import base64, importlib.util, io, json, os, unittest, urllib.error

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("cla", os.path.join(ROOT, ".github", "cla.py"))
cla = importlib.util.module_from_spec(spec); spec.loader.exec_module(cla)

user = lambda login, id, type="User": {"login": login, "id": id, "type": type}
OWNER, ANN, BEN = user("aviyam181199", 1), user("ann", 2), user("ben", 3)
CLAUDE = user("claude", 81847)   # what GitHub makes of noreply@anthropic.com: a user, not a bot
BOT = user("github-actions[bot]", 41898282, "Bot")


class FakeGitHub(cla.GitHub):
    def __init__(self, opener, *authors, signed=()):
        self.pr = {"user": opener, "head": {"sha": "abc"}, "base": {"repo": {"id": 9}}}
        self.commits = [{"author": a} for a in authors]
        self.file, self.sha, self.races = {"signedContributors": [{"name": "x", "id": i} for i in signed]}, 0, 0
        self.comments, self.statuses = [], []

    def say(self, who, body): self.comments.append({"id": len(self.comments) + 1, "user": who, "body": body, "created_at": "now"})

    def __call__(self, method, path, body=None):
        path, _, query = path.partition("?")
        if path == "/pulls/7": return self.pr
        if method == "GET" and path in ("/pulls/7/commits", "/issues/7/comments"):
            page = int(query.split("page=")[-1]); rows = self.commits if "commits" in path else self.comments
            return rows[(page - 1) * 100:page * 100]
        if path == "/issues/7/comments": return self.say(BOT, body["body"])
        if path.startswith("/issues/comments/"): self.comments[int(path.split("/")[-1]) - 1]["body"] = body["body"]; return
        if path == "/statuses/abc": self.statuses.append((body["context"], body["state"])); return
        assert path == "/contents/signatures/cla.json", path
        if method == "GET": return {"content": base64.b64encode(json.dumps(self.file).encode()).decode(), "sha": str(self.sha)}
        assert body["branch"] == "cla-signatures"
        if self.races:   # another pull request's signature came in between
            self.races -= 1; self.sha += 1; self.file["signedContributors"].append({"name": "other", "id": 100 + self.sha})
        if body["sha"] != str(self.sha): raise urllib.error.HTTPError(path, 409, "conflict", {}, io.BytesIO())
        self.file = json.loads(base64.b64decode(body["content"])); self.sha += 1


class TestCla(unittest.TestCase):
    def check(self, gh, left):
        self.assertEqual(cla.check(gh, 7, "https://cla"), left)
        self.assertEqual(gh.statuses[-1], ("cla", "failure" if left else "success"))

    def ids(self, gh): return [s["id"] for s in gh.file["signedContributors"]]

    def test_a_maintainers_pull_request_written_by_claude(self):   # red on #204, #207 and #209
        gh = FakeGitHub(OWNER, CLAUDE, CLAUDE); self.check(gh, []); self.assertEqual(gh.comments, [])

    def test_someone_elses_written_by_claude_is_signed_by_them(self):
        gh = FakeGitHub(ANN, CLAUDE); self.check(gh, ["ann"])
        self.assertIn("@ann needs", gh.comments[0]["body"]); self.assertNotIn("@claude", gh.comments[0]["body"])
        gh.say(ANN, cla.SENTENCE + "\n"); self.check(gh, [])
        self.assertEqual(gh.file["signedContributors"], [{"name": "ann", "id": 2, "comment_id": 2, "created_at": "now", "repoId": 9, "pullRequestNo": 7}])
        self.assertIn("Everyone has signed", gh.comments[0]["body"]); self.assertEqual(len(gh.comments), 2)

    def test_a_commit_in_a_maintainers_name_doesnt_help(self):   # anyone can write that name and email in a commit
        self.check(FakeGitHub(ANN, OWNER), ["ann"])

    def test_another_persons_commit_needs_their_signature(self):
        gh = FakeGitHub(OWNER, CLAUDE, BEN); self.check(gh, ["ben"])
        gh.say(ANN, cla.SENTENCE); gh.say(BEN, "I won't: " + cla.SENTENCE); self.check(gh, ["ben"]); self.assertEqual(self.ids(gh), [])
        gh.say(BEN, cla.SENTENCE); self.check(gh, []); self.assertEqual(self.ids(gh), [3])

    def test_signed_once_is_enough(self):
        gh = FakeGitHub(ANN, ANN, signed=[2]); self.check(gh, []); self.assertEqual(gh.comments, [])

    def test_an_email_of_no_account_is_the_openers(self):
        self.check(FakeGitHub(OWNER, None), []); self.check(FakeGitHub(ANN, None), ["ann"])

    def test_a_bots_pull_request(self):
        self.check(FakeGitHub(user("dependabot[bot]", 5, "Bot"), user("dependabot[bot]", 5, "Bot")), [])

    def test_the_agent_as_the_opener_isnt_let_through(self): self.check(FakeGitHub(CLAUDE, CLAUDE), ["claude"])

    def test_it_asks_once_and_reads_every_page(self):
        gh = FakeGitHub(ANN, *[CLAUDE] * 100, BEN); self.check(gh, ["ann", "ben"]); self.check(gh, ["ann", "ben"])
        self.assertEqual(len(gh.comments), 1)
        for _ in range(100): gh.say(OWNER, "hm")
        gh.say(ANN, cla.SENTENCE); self.check(gh, ["ben"]); self.assertIn("@ben needs", gh.comments[0]["body"])

    def test_a_contributor_cant_pose_as_our_comment(self):
        gh = FakeGitHub(ANN, ANN); gh.say(ANN, cla.MARK); self.check(gh, ["ann"]); self.assertEqual(len(gh.comments), 2)

    def test_two_signatures_at_once(self):
        gh = FakeGitHub(ANN, ANN); gh.say(ANN, cla.SENTENCE); gh.races = 2; self.check(gh, []); self.assertEqual(self.ids(gh), [101, 102, 2])
        gh = FakeGitHub(ANN, ANN); gh.say(ANN, cla.SENTENCE); gh.races = 3
        with self.assertRaises(urllib.error.HTTPError): cla.check(gh, 7, "https://cla")
        self.assertEqual(gh.statuses, [])


if __name__ == "__main__": unittest.main()
