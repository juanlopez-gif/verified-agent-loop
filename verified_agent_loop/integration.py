#!/usr/bin/env python3
"""verified-agent-loop — from an approved commit to a published main.

Part of the controller (a mixin of loop.Controller), kept in its own module since 1.7.0 so that approval, the identity
of the final tree, the merge, the move of main and the reconciliation with the remote stay together.
Standard library only.
"""
from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import checks as K  # noqa: E402
import contract as C  # noqa: E402
import guards as G  # noqa: E402
import records as R  # noqa: E402
from project import git  # noqa: E402


class Integration:
    def _check_doc(self, st, c, doc, branch, is_gate, phase, header) -> str | None:
        repo = self.pj.repo()
        base = st.get("verified_commit") or git(repo, "rev-parse", "main")[1]
        rc, full = git(repo, "rev-parse", "--verify", "-q", f"{doc['doc_commit']}^{{commit}}")
        doc["doc_commit"] = doc["doc_commit"] if rc else full   # a short id is the same commit
        if git(repo, "rev-parse", f"refs/heads/{branch}")[1] != doc["doc_commit"] or doc["branch"] != branch:
            return f"documentation commit is not the head of {branch}"
        if git(repo, "status", "--porcelain")[1]:
            return "working tree not clean after documentation"
        rc, names = G.names(repo, f"{base}..{doc['doc_commit']}")
        if rc:
            return "cannot list what the documentation commit changes"
        non_doc = [f for f in names if not self.is_doc(f)]
        if (ctl := [f for f in names if C.match_any(f, G.control_files(self.cfg, self.pj))]):
            return (f"the documentation commit changes {ctl}, which govern the loop (plan, rules, invariants): the "
                    "documenter never changes them; that takes a task whose contract allows it, and its verification")
        if is_gate:
            hp = self.cfg["health_report_path"].format(phase=phase["id"])
            if git(repo, "cat-file", "-e", f"{doc['doc_commit']}:{hp}")[0]:
                return f"phase gate needs the health report {hp}"
        # Final content check: whatever the verifier says, the content that will be integrated must respect
        # the contract scope and budget (documentation is the documenter's own scope). Metrics are recomputed.
        mb = git(repo, "merge-base", "main", doc["doc_commit"])[1]
        if st.get("verified_commit"):   # the documenter's right to the findings file never covers the implementer
            if self.cfg["findings_file"] in G.names(repo, f"{mb}..{st['verified_commit']}")[1]:
                return f"the verified implementation touches the findings file {self.cfg['findings_file']}"
        owned = tuple(self.cfg["documenter_owned_docs"]) + (
            (self.cfg["health_report_path"].format(phase=phase["id"]),) if is_gate else ())
        st["doc_owned"] = list(owned)
        fin = self.changes(repo, mb, doc["doc_commit"], c, doc_exempt=True, doc_owned=owned)
        st["changes"] = {k: fin[k] for k in ("files", "net_loc", "measured", "drift")}
        if fin["out_of_scope"] or fin["over_budget"]:
            return (f"the documentation commit brings content outside the contract: out of scope {fin['out_of_scope']}, "
                    f"over budget {fin['over_budget']} (scope changes need a contract revision)")
        if non_doc:   # documentation touched executable content: the integrated tree must be re-verified
            self.log(f"{st['task_id']}: documenter changed non-doc files {non_doc}; re-verifying")
            if self.verify(st, c, header, doc["doc_commit"]) != "PASS":   # verified_commit stays the approved one
                return f"re-verification after documentation changes failed ({non_doc})"
        elif names and (err := self.run_checks(st, c, doc["doc_commit"], "mechanical")):
            # The PASS was given to the verified tree; documentation is content too, and a contract may check it.
            return (f"a contract check that passed on the verified commit fails on the documentation commit ({err}): "
                    "the documenter must not change what the contract checks")
        return None

    def integrate(self, st: dict, c: dict) -> str | None:
        """Merge in a temporary worktree; run checks on the tree that will be integrated if main moved
        or the risk requires it; then fast-forward main. A stale PASS never accepts a different tree."""
        repo, tid = self.pj.repo(), st["task_id"]
        head = (st.get("doc") or {}).get("doc_commit") or st.get("verified_commit")
        if not head:
            st["status"] = "PUBLISHING"
            return None
        if (err := G.approved(repo, st, head, self.is_doc)):
            return err
        if st.get("merge_sha") and not git(repo, "merge-base", "--is-ancestor", st["merge_sha"], "main")[0]:
            st["status"] = "PUBLISHING"   # already merged before an interruption
            return None
        main = git(repo, "rev-parse", "main")[1]
        # The merged tree differs from the verified tree iff main has commits the verified head lacks.
        moved = git(repo, "merge-base", "--is-ancestor", main, head)[0] != 0
        tmp = Path(tempfile.mkdtemp(prefix="val-merge-"))
        wt = tmp / "wt"
        try:
            rc, out = git(repo, "worktree", "add", "--detach", str(wt), main)
            if rc:
                return f"cannot create merge worktree: {out[:200]}"
            ident = [] if git(repo, "config", "user.email")[1] else ["-c", "user.name=verified-agent-loop", "-c",
                                                                       "user.email=verified-agent-loop@localhost"]
            rc, out = git(wt, *ident, "merge", "--no-ff", "-m", f"Merge {tid}\n\nTask: {tid}\nMerged-by: verified-agent-loop", head)
            if rc:
                return f"merge conflict: {out[:300]}"
            merge_sha = git(wt, "rev-parse", "HEAD")[1]
            # What main receives is the merge, not the branch: git can carry a change of the branch into a file
            # the contract forbids (renamed on main meanwhile). Scope and budget are measured again on it.
            got = self.changes(repo, main, merge_sha, c, doc_exempt=True, doc_owned=tuple(
                st.get("doc_owned") or self.cfg["documenter_owned_docs"]))
            if got["out_of_scope"] or got["over_budget"]:
                return (f"the merge would bring into main content outside the contract: out of scope "
                        f"{got['out_of_scope']}, over budget {got['over_budget']} (main changed under the task)")
            code = [f for f in G.names(repo, f"{main}...{head}")[1] if not self.is_doc(f)]
            if (err := G.merged_checks(self.cfg, c, wt, moved, bool(code), self.pj.tasks / tid / "integration_check.log")):
                return err
        finally:
            git(repo, "worktree", "remove", "--force", str(wt))
            shutil.rmtree(tmp, ignore_errors=True)
        if git(repo, "checkout", "main")[0] or git(repo, "merge", "--ff-only", merge_sha)[0]:
            return "fast-forward of main failed"
        st["merge_sha"], st["status"] = merge_sha, "PUBLISHING"
        R.save(self.pj, main=merge_sha)
        self._op(st, {"op": "merge", "sha": merge_sha})
        self.save(st)
        return None

    def sync_check(self) -> None:
        """Before new work: local main must contain the remote main (no silent divergence)."""
        repo, r = self.pj.repo(), self.cfg["remote"]
        if not repo or r["mode"] == "none" or git(repo, "config", "--get", f"remote.{r['name']}.url")[0]:
            return
        if git(repo, "fetch", r["name"], "main", timeout=300)[0] == 0 and \
                git(repo, "merge-base", "--is-ancestor", "FETCH_HEAD", "main")[0]:   # what was fetched, not a tracking ref
            self.ask("Local main does not contain the remote main (divergence). Reconcile and answer 'continue'.")

    def publish(self, st: dict) -> str | None:
        """Fail-closed push gate, push, and SHA reconciliation. No reset on ambiguity."""
        repo, r = self.pj.repo(), self.cfg["remote"]
        if not repo or not st.get("merge_sha"):
            return None
        has_remote = git(repo, "config", "--get", f"remote.{r['name']}.url")[0] == 0
        if r["mode"] == "none" or (not has_remote and not self.pj.remote_required()):
            self.log(f"{st['task_id']}: local integration only ({'no remote in this project' if r['mode'] == 'none' else 'remote not required yet'})")
            return None
        if not has_remote:
            return f"remote '{r['name']}' is required but not configured"
        rc, ls = git(repo, "ls-remote", r["name"], "refs/heads/main", timeout=120)
        if rc:
            return f"cannot read the remote main ({ls[:200]})"
        remote_main = ls.split()[0] if ls.strip() else None   # the remote's own answer, never a tracking ref
        if remote_main and git(repo, "cat-file", "-e", f"{remote_main}^{{commit}}")[0]:
            git(repo, "fetch", r["name"], "main", timeout=300)
            if git(repo, "cat-file", "-e", f"{remote_main}^{{commit}}")[0]:
                return f"the remote main ({remote_main[:12]}) cannot be fetched: reconcile manually"
        if remote_main == st["merge_sha"] or (remote_main and not git(repo, "merge-base", "--is-ancestor",
                                                                     st["merge_sha"], remote_main)[0]):
            return None   # already published (e.g. before an interruption)
        rng = f"{remote_main}..{st['merge_sha']}" if remote_main else st["merge_sha"]
        err = G.push_gate(self.cfg, repo, rng)
        if err:
            return f"push gate: {err}"
        rc, out = git(repo, "push", r["name"], f"{st['merge_sha']}:refs/heads/main", timeout=600)
        rc2, ls = git(repo, "ls-remote", r["name"], "refs/heads/main", timeout=120)
        got = ls.split()[0] if rc2 == 0 and ls else None
        self._op(st, {"op": "push", "rc": rc, "remote": got})
        if got == st["merge_sha"]:
            return None
        if got == remote_main:
            return f"push not received by the remote (rc {rc}): {out[:200]}; local main keeps the merge"
        return f"ambiguous remote state (remote main {got}); reconcile manually"

    def post_merge(self, tid: str, sha: str) -> None:
        """The check a merge owes. The debt is on record from before the task is DONE until the check has an
        answer; with `post_merge_check.on_unknown = "ask"` a check without a result (no run, timeout, the CI
        service failing) is not an answer: the operator decides, and may have it run again."""
        R.save(self.pj, post_merge=[tid, sha])   # owed until it has an answer: a cut here repeats it on start
        while True:
            pm, det = K.post_merge(self.cfg, self.pj, tid, sha)
            if pm in ("RED", "UNKNOWN"):
                self.log(f"{tid}: post-merge check {pm} — {det[:300]}")
            if pm != "UNKNOWN" or (self.cfg.get("post_merge_check") or {}).get("on_unknown", "continue") != "ask":
                break
            if self.ask(f"{tid}: the post-merge check of {sha[:12]} gave no result ({det[:300]}). Answer 'continue' "
                        "to run it again, or 'skip' to go on without it.").strip().lower() == "skip":
                break
        R.save(self.pj, post_merge=None)
        if pm == "RED":
            self.notify(f"main is RED after {tid}: {det[:300]}")
