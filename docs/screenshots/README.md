# Screenshots

The Builder Center submission needs 2 to 3 screenshots of the working build. Capture them from the
control room (<http://localhost:8501>, see [DEMO.md](../../DEMO.md)) after running both modes with
chaos seed 9.

| File | Tab | What it must show |
|---|---|---|
| `01-ledger.png` | 📒 Dispatch ledger | Naive: red duplicate rows and MISSED households. Nine Lives: all green |
| `02-report.png` | 📊 Report | Merge precision and recall, review count, duplicates 0, missed 0, tokens, cost |
| `03-approval.png` | ✅ Approvals | The "suspended on durable callbacks, no compute billed" banner with proposals waiting |

Before saving, check that no screenshot shows an AWS account id, an ARN or a durable callback id.
The control room never displays them; terminal output from `infra/status.sh` and `--approve ui` does.
