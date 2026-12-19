#!/usr/bin/env python3
"""verified-agent-loop — the operator's mailbox: pause, stop, questions and answers, and who moved main.

Part of the controller (a mixin of loop.Controller), kept in its own module since 1.7.0 so that the identity of a
question, its persistence and the meaning of an answer are decided in one place.
Standard library only.
"""
from __future__ import annotations

import datetime as dt
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import guards as G  # noqa: E402
import records as R  # noqa: E402
from project import NeedUser, Stop, git, now  # noqa: E402

REDESIGNABLE = ("READY", "IMPLEMENTING", "VERIFYING")   # stages at which the operator may send a task back
Redesign = type("Redesign", (Exception,), {})   # the operator answered REDESIGN about the open task


class Mailbox:
    def checkpoint(self) -> None:
        """Defined pause/stop point: before and after every session and before integration."""
        if (self.pj.ctl / "STOP").exists():
            (self.pj.ctl / "STOP").unlink()
            raise Stop("STOP requested")
        said = False
        while (self.pj.ctl / "PAUSE").exists():
            if not said:
                self.log("PAUSE: waiting until control/PAUSE is removed")
                said = True
            time.sleep(30)
            if (self.pj.ctl / "STOP").exists():
                (self.pj.ctl / "STOP").unlink()
                raise Stop("STOP requested during pause")

    def ask(self, question: str) -> str:
        q, a = self.pj.ctl / "QUESTION.md", self.pj.ctl / "ANSWER.md"
        self.pj.ctl.mkdir(parents=True, exist_ok=True)
        if R.load(self.pj)["pending_question"] != question or not q.exists():
            a.unlink(missing_ok=True)   # an answer written while the controller was down belongs to this question
        R.save(self.pj, pending_question=question)
        q.write_text(f"# Question from the controller ({now()})\n\n{question}\n\nWrite your answer in {a}.\n"
                     "It is appended to INSTRUCTIONS.md (read by the decider). Answer exactly STOP to stop.\n",
                     encoding="utf-8")
        self.status(f"WAITING FOR YOUR ANSWER: {question}")
        self.notify(f"needs a decision: {question[:600]}")
        waited = 0
        while waited < self.cfg["max_answer_wait_s"]:
            if (self.pj.ctl / "STOP").exists():
                (self.pj.ctl / "STOP").unlink()
                raise Stop("STOP requested while waiting for an answer")
            if a.exists() and a.read_text(encoding="utf-8").strip():
                ans = a.read_text(encoding="utf-8").strip()
                with (self.pj.ctl / "INSTRUCTIONS.md").open("a", encoding="utf-8") as fh:
                    fh.write(f"\n## {now()}\n**Question:** {question}\n\n**User answer:** {ans}\n")
                hist = self.pj.ctl / "history"
                hist.mkdir(exist_ok=True)
                stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
                q.rename(hist / f"{stamp}_question.md")
                a.rename(hist / f"{stamp}_answer.md")
                R.save(self.pj, pending_question="")
                self.log(f"ANSWER: {ans[:200]}")
                if ans.upper() == "STOP":
                    raise Stop("user answered STOP")
                if ans.upper().startswith("REDESIGN") and (self.open_st or {}).get("status") in REDESIGNABLE:
                    raise Redesign(ans[8:].strip(" :.\n") or f"the operator answered REDESIGN to: {question}")
                return ans
            step = max(1, min(20, self.cfg["max_answer_wait_s"] - waited))
            time.sleep(step)
            waited += step
        raise NeedUser(question)

    def guard_main(self, when: str) -> None:
        """Only the controller moves main. A commit a role made there was never verified (review 1.6.2, 02)."""
        repo = self.pj.repo()
        cur, was = (git(repo, "rev-parse", "refs/heads/main")[1] if repo else ""), R.load(self.pj)["main"]
        if was and cur != was:
            self.ask(G.MAIN_MOVED.format(when=when, was=was, cur=cur))
            cur = git(repo, "rev-parse", "refs/heads/main")[1]
        R.save(self.pj, main=cur)
