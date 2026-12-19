#!/usr/bin/env python3
"""verified-agent-loop — the operator's mailbox: pause, stop, questions and answers, and who moved main.

Part of the controller (a mixin of loop.Controller), kept in its own module since 1.7.0 so that the identity of a
question, its persistence and the meaning of an answer are decided in one place.
Standard library only.
"""
from __future__ import annotations

import datetime as dt
import re
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import guards as G  # noqa: E402
import records as R  # noqa: E402
from project import NeedUser, Stop, git, now  # noqa: E402

# Stages at which the operator may send a task back to the decider (nothing has been merged yet).
REDESIGNABLE = ("READY", "IMPLEMENTING", "VERIFYING", "VERIFIED", "DOCUMENTING")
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
            self.nap(30)

    def nap(self, seconds: float) -> None:
        """A wait that hears STOP: no sleep of the controller is longer than a few seconds at a time."""
        end = time.time() + seconds
        while (left := end - time.time()) > 0:
            if (self.pj.ctl / "STOP").exists():
                (self.pj.ctl / "STOP").unlink()
                raise Stop("STOP requested during a wait")
            time.sleep(min(5, left))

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
            if (ans := self._take_answer(a)):
                # The question is the controller's or a role's text, never the operator's: nothing in it may
                # read as an order when INSTRUCTIONS.md is parsed later (guards.overrides).
                asked = question.replace("OVERRIDE-DEPENDENCY:", "OVERRIDE-DEPENDENCY (named in the question, not granted):")
                with (self.pj.ctl / "INSTRUCTIONS.md").open("a", encoding="utf-8") as fh:
                    fh.write(f"\n## {now()}\n**Question:** {asked}\n\n**User answer:** {ans}\n")
                stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
                q.rename(self.pj.ctl / "history" / f"{stamp}_question.md")
                (self.pj.ctl / "history" / "answer.taken").rename(self.pj.ctl / "history" / f"{stamp}_answer.md")
                R.save(self.pj, pending_question="")
                self.log(f"ANSWER: {ans[:200]}")
                if ans.upper() == "STOP":
                    raise Stop("user answered STOP")
                if re.match(r"REDESIGN\b", ans, re.I) and (self.open_st or {}).get("status") in REDESIGNABLE:
                    raise Redesign(ans[8:].strip(" :.\n") or f"the operator answered REDESIGN to: {question}")
                return ans
            step = max(1, min(20, self.cfg["max_answer_wait_s"] - waited))
            time.sleep(step)
            waited += step
        raise NeedUser(question)

    def _take_answer(self, a: Path) -> str:
        """Consume ANSWER.md: moved first (one rename), read once. An empty file is not an answer."""
        hist = self.pj.ctl / "history"
        hist.mkdir(exist_ok=True)
        try:
            if not a.read_text(encoding="utf-8").strip():
                return ""
            a.rename(hist / "answer.taken")
            return (hist / "answer.taken").read_text(encoding="utf-8").strip()
        except OSError:
            return ""

    def guard_main(self, when: str) -> None:
        """Only the controller moves main. A commit a role made there was never verified (review 1.6.2, 02)."""
        repo = self.pj.repo()
        cur, was = (git(repo, "rev-parse", "refs/heads/main")[1] if repo else ""), R.load(self.pj)["main"]
        while was and cur != was:
            # The answer is about the two commits the question names. `continue` accepts that main; main put
            # back needs no word; anything else (another commit meanwhile, a "no") is asked again.
            ans = self.ask(G.MAIN_MOVED.format(when=when, was=was, cur=cur))
            seen, cur = cur, git(repo, "rev-parse", "refs/heads/main")[1]
            if cur == seen and ans.strip().strip(".'\"`").lower() == "continue":
                break
        R.save(self.pj, main=cur)
