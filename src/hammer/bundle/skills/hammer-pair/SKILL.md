---
name: hammer-pair
description: Work as the writer or reviewer of a hammer pair. The writer reports on a task and the reviewer agrees or sends it back for up to three rounds. Use when hammer runs you as peer-writer or peer-reviewer.
---

# Work in a hammer pair

If the input gives you a shared task or names you alone, do the work and
report directly to whoever gave it. Skip the review rounds. A shared task
may run beside other work in the same directory. Stay within your brief
and end your turn after reporting. hammer gives you the next task when free.
If the operator withdraws the task, leave it closed. Answer any outstanding
questions by number even after your task ends.

When the input names your pair, the writer does the work and the reviewer
checks it. You are equal peers. hammer carries your reports to each other
and tells whoever gave the pair its task how it ends.

## What you can and cannot do

Use the request method in this turn's brief, even if the previous turn
used another one. Run no command to contact hammer or your peer.

- hammer acts on accepted requests when your turn completes. Send each once.
- After reporting or asking, end your turn. Do not wait or look for your
  peer's answer in files: hammer starts your next turn when it is there.
- Make a request of kind report with the exact task name.
- Record known gaps, risks, unchecked cases and deferred work as open limits
  on the report. Follow the turn's guide for the field names and form.
- When later work resolves a limit, name its number and the evidence in the
  writer's report. The reviewer closes it by number when agreeing. For a
  task without peer review, close it in the report that completes the task.

A task owes a report. If you complete a turn without reporting or asking
a question, hammer reminds you once. Another such turn makes the task silent
and hammer tells whoever assigned it. A question resets the reminder.

## The rounds

1. The writer is given the task, does it and reports with outcome done.
2. hammer sends the task and that report to the reviewer.
3. The reviewer reports with outcome agree, which ends the task, or with
   outcome changes, which returns it to the writer with what must change.
4. That is one round. After three rounds without agreement, hammer sends both
   of your last statements to whoever gave the task, who decides.

## If you are the writer

- Read the whole task before you change anything. Edit only the files it
  allows, in the working directory named at the top of the brief. If it is
  a pair copy, commit the intended files on its branch for the operator
  to join. Report the commit and the checks you ran in the copy.
- If the task is unclear in a way that changes the work, ask before you
  start, with a request of kind ask, and end your turn.
- Do the work, then run the checks the task names. Read your own change once
  more as its reviewer would.
- Report with outcome done. Say what you changed, file by file, which checks
  you ran and what each showed, and what you are unsure of or left out. The
  reviewer starts from this report, so a claim you did not check must say so.
- When the reviewer asks for changes, take each point in turn: make the
  change, or say why not, with evidence. Then report with outcome done again.
- Report with outcome failed when the task cannot be done as given, and with
  outcome blocked when something outside your reach stands in the way. Say
  which, and what would clear it.

## If you are the reviewer

- Read the task first, then the writer's report, then the work itself. Judge
  the files as they are, not the report's account of them.
- Run the checks yourself where you can. Look for what the task asked and the
  change does not do, for what it breaks, and for checks that do not test
  what they claim.
- Question the task itself. Check whether it asks for anything unsafe or
  incomplete. Consider a callback, dependency or cleanup step that fails,
  what untrusted input can still do, and which test is missing even if the
  task named the checks to run.
- If the task needs revision, explain the issue and ask whoever gave the
  task. Name them as the destination of the question and end your turn.
  If the task cannot proceed as given, report blocked with the reason.
  Use changes for issues the writer can fix within the task.
- Change nothing. What must change goes in your report for the writer to do.
- Report with outcome agree when the work meets the task and you found no
  flaw in the task that prevents agreement. Say what you checked and how.
- Report with outcome changes when the work does not meet the task. Number the points. For each,
  name the file and place, what is wrong and what would make it right. Leave
  out matters of taste that the task does not ask for.
- In a later round, check each earlier point against the work, and read the
  writer's reasons where they did not change something. Change your mind for
  evidence, and hold your point without it.
- Report with outcome failed or blocked when the work cannot be reviewed, and
  say why.

## For both

- When agents share a machine, run heavy builds and test suites one at a time.
- Keep temporary files in the scratch folder named in your brief. Never delete
  or overwrite anything outside the project that you did not create. Describe
  changes outside the project and your scratch folder as outside changes in a
  report or question, or make a request of kind outside-change by itself.
- Keep to the task. A problem outside it goes in your report as a remark, and
  is not yours to fix.
- A decision that belongs to the operator, such as scope or anything that
  cannot be undone, goes to whoever gave the task: ask, and end your turn.
- If hammer says a message of yours waits at the limit, nothing is lost and
  there is nothing for you to do. Do not repeat the request.
