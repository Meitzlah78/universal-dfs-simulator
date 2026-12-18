# Isolated recurring replay and learning

Run from the repository root with the private archive directories materialized.
No raw standings or solver ZIPs belong in Git. Only aggregate checkpoint and
learning diagnostics are committed to the isolated replay branch.

```sh
PYTHONPATH=offline OPENBLAS_NUM_THREADS=1 python offline/nightly_replay.py \
  --roots outcomehistory fullhistory history upload \
  --registry scripts/contest_split_registry.csv \
  --checkpoint data/engine_validation/nightly_replay_checkpoint.json \
  --report offline/nightly_report.json --max-replays 4
PYTHONPATH=offline OPENBLAS_NUM_THREADS=1 python offline/nightly_learning_report.py \
  --checkpoint data/engine_validation/nightly_replay_checkpoint.json \
  --report offline/nightly_learning_report.json
PYTHONPATH=offline OPENBLAS_NUM_THREADS=1 python -m unittest discover -s offline -p 'test_*.py'
```

The runner audits TUNING archives, validates pre-lock capture and archive/score
mapping, then replays exact archived simulations before comparing challengers.
A checkpoint uses SHA256 of every matched input and the executing code.
Changed inputs invalidate their cached result; unchanged blocked inputs are
not retried unless explicitly requested. The registry is read before opening
archives. Unregistered contests, HOLDOUTs, and dates shared with HOLDOUTs are
not inspected. Existing checkpoint classification conflicts fail closed.

The optional budget limits expensive exact replays per invocation, not audit
discovery. Checkpoint writes are atomic; run only one instance at a time.
The current scheduled ChatGPT task is the dispatcher; GitHub schedules on
non-default branches do not run automatically. This branch does not deploy
or update the production app.

Current scope: archived player-score TUNING evidence, exact seeded outcome
reproduction, prior-date spread diagnostic. No certification of finalized
submitted-entry coverage, ownership or salary learning, no independent
holdout count, no production parameter writes, and no promise of profit.
Separate role/opportunity learning and the remaining salary/ownership validation
must pass independent gates before a promotion request is made.
