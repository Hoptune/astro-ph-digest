import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from store_ingest import store


class StorageTest(unittest.TestCase):
    def test_isolated_worktree_preserves_old_dates_and_ignores_stale_batches(self):
        with tempfile.TemporaryDirectory() as temp:
            base=Path(temp)
            remote=base/"remote.git"
            repo=base/"collector"
            def git(*args,cwd=base):
                return subprocess.check_output(["git",*args],cwd=cwd,text=True).strip()
            git("init","--bare",str(remote))
            git("init","-b","main",str(repo))
            git("config","user.name","Test",cwd=repo)
            git("config","user.email","test@example.invalid",cwd=repo)
            git("remote","add","origin",str(remote),cwd=repo)
            (repo/"README.md").write_text("collector")
            git("add","README.md",cwd=repo)
            git("commit","-m","Main",cwd=repo)
            git("switch","-c","arxiv-ingest",cwd=repo)
            def batch(day,pid):
                dest=repo/"ingest"/day
                dest.mkdir(parents=True,exist_ok=True)
                chunk=f"ingest/{day}/papers-01.jsonl"
                p={"id":pid,"source":"https://arxiv.org/abs/"+pid,"title":"Title","authors":["Author"],"abstract":"Abstract","subjects":"astro-ph.CO"}
                (repo/chunk).write_text(json.dumps(p)+"\n")
                m={"date":day,"source_policy":"official arXiv only","complete_astro_ph":True,"paper_count":1,"files":[chunk]}
                (dest/"manifest.json").write_text(json.dumps(m))
                (repo/"ingest/latest.json").write_text(json.dumps(m))
            batch("2026-11-26","2611.12345")
            git("add","ingest",cwd=repo)
            git("commit","-m","Initial archive",cwd=repo)
            git("push","origin","arxiv-ingest",cwd=repo)
            git("switch","main",cwd=repo)
            original=git("ls-remote","origin","refs/heads/arxiv-ingest",cwd=repo)
            # Reproduce the original checkout collision: same untracked paths.
            batch("2026-11-26","2611.12346")
            store(repo)
            self.assertEqual(git("ls-remote","origin","refs/heads/arxiv-ingest",cwd=repo),original)
            self.assertEqual(git("branch","--show-current",cwd=repo),"main")
            batch("2026-11-30","2611.12347")
            store(repo)
            git("fetch","origin","arxiv-ingest",cwd=repo)
            self.assertEqual(json.loads(git("show","FETCH_HEAD:ingest/latest.json",cwd=repo))["date"],"2026-11-30")
            self.assertEqual(json.loads(git("show","FETCH_HEAD:ingest/2026-11-26/papers-01.jsonl",cwd=repo))["id"],"2611.12345")
            newest=git("ls-remote","origin","refs/heads/arxiv-ingest",cwd=repo)
            batch("2026-11-25","2611.12348")
            store(repo)
            self.assertEqual(git("ls-remote","origin","refs/heads/arxiv-ingest",cwd=repo),newest)
            batch("2026-12-01","2612.12345")
            (repo/"ingest/2026-12-01/papers-01.jsonl").write_text("")
            with self.assertRaises(ValueError):
                store(repo)
            self.assertEqual(git("ls-remote","origin","refs/heads/arxiv-ingest",cwd=repo),newest)
            self.assertEqual(git("branch","--show-current",cwd=repo),"main")


if __name__=="__main__":
    unittest.main()
