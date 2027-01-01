# Receipts

A task counts as done only after plain code has looked in the database and found exactly what was
planned.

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
