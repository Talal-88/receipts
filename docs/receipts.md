# Receipts

A task counts as done only after plain code has looked in the database and found exactly what was
planned. Then it gets a receipt, which lists the checks it passed.

## A task, step by step

`run_task` in `src/receipts/tasks.py` does this:

1. It takes a lock, so only one task runs at a time. A second one is turned away.
2. It writes down the task and its plan. The plan cannot be changed after that.
3. It lets the work happen in one transaction and ignores what the work says about itself.
4. It runs the check below before saving. If anything is not as planned, or the work stopped with an
   error, everything it did is undone.
5. It saves the work and checks again, now as the other login. If all of it holds, the receipt and
   the status "done" are written together. If not, the task is "failed", with the reasons in its
   notes.

A task that was [waiting for a person](approvals.md) goes the same way once it is approved. Instead
of step 2 it is opened, with the plan that it has had from the start.

After a crash the task is still open, and nobody knows how far it got. It is checked before another
task can start.

## The check

The plan is made before the work starts and says which rows will be added. Afterwards the verifier
(`src/receipts/verifier.py`) reads the change log and the shop's tables for itself. It never asks
whoever did the work. All of this must hold:

1. **Every planned change was made.** Each planned row has an entry of its own in the change log.
2. **Nothing else was changed.** An entry that was not planned is a problem, whether it is a second
   refund, another order or a product's stock.
3. **The shop matches the change log.** The rows are still what the log says, in case something
   changed them without leaving an entry.
4. **No order got back more than was paid.**

The tests use workers that do nothing, refund twice, refund the wrong amount or the wrong order, or
change something on the side, and expect every one of them to be caught.

## Seeing one

`GET /api/tasks/{id}` returns a task with its plan, every change it made, and its receipt. Without a
receipt, the notes say why: what the check found, or why the work stopped. If the task came from an
email, that is there too, with what each [agent](agents.md) did about it.

## Who issues it

Not whoever did the work. The database has a login for each side:

| | Work (`receipts_app`) | Check (`receipts_verifier`) |
|---|---|---|
| Add or cancel a refund, change an order's status or a product's stock | yes | no |
| Open a task, set its status and notes | no | yes |
| Write down what an agent did | no | yes |
| Issue a receipt | no | yes |
| Change a plan, a receipt, the change log or what an agent did | no | no |

## Limits

- The check compares with the plan, so a wrong plan that is carried out exactly still passes. For
  an email the plan comes from a model. That is why plain code works out the answer as well, and
  only lets a plan through [if both agree](agents.md#checking-the-plan).
- Work that was already saved and then fails the second check stays in the shop until a person looks
  at it. If it was only refunds, they can be [undone](refunds.md#taking-a-refund-back).
- One program holds both logins. Keeping them apart guards against mistakes and misbehaving tools,
  not against someone who can read `.env`.
- Loading the sample shop is a task too, but it is marked done without a check or a receipt.
