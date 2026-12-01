<p align="center">
  <img src="docs/images/nine-lives-mascot.png" width="220"
       alt="Nine Lives mascot: an orange rescue cat in a life vest with a radio, holding a tablet where a house, a family and supplies all lead to one rescue boat">
</p>

# Nine Lives demo

How to start the control room and run the demo. Everything below runs from the `nine-lives/` folder.

## 0. One-time setup

- Python 3.13 and AWS CLI v2, signed in to an account with Lambda durable functions
- Bedrock access to an Anthropic model. A new account needs the **Anthropic use case details** form
  submitted once; until then every model call fails (see Troubleshooting)

```bash
python3.13 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
PYTHON=.venv/bin/python infra/deploy.sh      # AWS demo only: 3 tables, IAM role, durable function
```

## 1. Start the control room

Against the deployed AWS stack (the real demo):

```bash
aws sts get-caller-identity          # confirms you are signed in; if it fails, run: aws login
.venv/bin/streamlit run ui/app.py
```

Then open **<http://localhost:8501>**.

Offline, with no AWS and no network (rehearsal or backup):

```bash
NINE_LIVES_TARGET=local .venv/bin/streamlit run ui/app.py
```

Then open **<http://localhost:8501>**.

> [!TIP]
> Check the command bar at the top. On AWS it shows `us-east-1`, `3 tables` and the Haiku model with
> green lights. Offline it shows `local runner`, `in-memory` and an amber `scripted model`.

## 2. Run the demo (about 60 seconds)

In the sidebar, keep **Chaos seed 9** and the **Chaos switch** on.

| Step | Do this | Show this | Say this |
|---|---|---|---|
| 1 | Open the **📨 Messages** tab | 30 messages in English, Spanish and Vietnamese, the same households repeated | "When floods overwhelm 911, people post for help, often the same family in several languages." |
| 2 | Click **▶ Run naive baseline** | Scoreline at the top | "First, the same agent without durability or idempotency, with nine failures injected." |
| 3 | Click **▶ Run Nine Lives** | **🗺 Tactical map**: the ops feed lists 💥 injected failures and 🛡 duplicates blocked | "Same seed, same nine failures, now on Lambda durable functions." |
| 4 | Open **✅ Approvals** and wait a few seconds | The blue banner: "suspended on durable callbacks, no compute billed" | "Nothing is sent without a coordinator. While we decide, the run uses no compute." |
| 5 | Click **Approve all** on both runs | Map arcs turn from orange to green | "A human approves." |
| 6 | Open **📒 Dispatch ledger** | Naive: red rows (two boats to one house) and MISSED households. Nine Lives: all green | "The naive run sent two boats to one house and nobody to two others." |
| 7 | Open **📊 Report** | Merge precision and recall, review count, duplicates 0, missed 0, cost | "Every household got exactly one boat." |
| 8 | Close | The scoreline: 9/9 lives spent, 0 households harmed | "AI proposes, the database enforces, a human approves." |

What the numbers should show (AWS, seed 9, 30 messages, 12 true households):

| | Naive | Nine Lives |
|---|:---:|:---:|
| Merge precision / recall | 100% / 79% | 100% / 100% |
| Duplicate dispatches | 2 | 0 |
| Missed households | 2 (an elderly man needing insulin, an apartment block) | 0 |
| Model cost (list prices) | $0.27 | $0.26 |

The offline run uses a scripted model, so its figures can differ slightly. Recorded runs are in
`docs/evidence/`.

Each AWS run takes about two minutes, mostly model calls. Start both runs before you begin talking,
or start them during step 1.

## 3. If the UI fails: command-line demo

The same demo in the terminal, with a prompt to approve (FR-14):

```bash
.venv/bin/python cli/run_demo.py --target aws        # against AWS
.venv/bin/python cli/run_demo.py --target local      # offline
```

Add `--approve auto` to approve without prompts, or `--seed N` to change the chaos seed.
Press Enter at each **Approve all N? [Y/n]** prompt. Proposals can arrive in a few batches, so you may be
asked more than once.

Proof that the approval wait used no compute (AC-5), from Lambda's own records:

```bash
.venv/bin/python cli/evidence.py <run_id>            # run id is shown at the top of each run
```

## 4. Record the backup video

A recorded 90-second run is in the repository: [watch it on GitHub](https://github.com/zackria/Nine-Lives/blob/main/docs/video/nine-lives-rescue-90s.mp4).

To record a new one:

In the control room, open the **⋮** menu (top right), choose **Record a screencast**, run steps 1 to
8, then stop the recording. Keep it under 2 minutes.

## 5. Troubleshooting

| Problem | Fix |
|---|---|
| Browser shows "connection refused" | Streamlit is not running. Start it with step 1 and keep that terminal open |
| Port 8501 is busy | Run `.venv/bin/streamlit run ui/app.py --server.port 8502` and open <http://localhost:8502> |
| AWS errors or an empty page on the AWS target | Your sign-in expired. Run `aws login`, then restart Streamlit |
| `Model use case details have not been submitted` | Submit the Anthropic use case form in the Bedrock console (*Model access*), as the account owner |
| Runs stay on "STARTING" | The stack is not deployed. Run `PYTHON=.venv/bin/python infra/deploy.sh` |
| Map is blank on a slow network | Map tiles come from the internet. Arcs and dots still draw; use the offline target if needed |
| Wrong fonts on a slow network | Fonts fall back to system fonts; nothing else changes |

> [!WARNING]
> Don't screenshot terminal output that shows callback ids or `build/endpoints.md`: both contain your
> AWS account id. The control room never shows them.

## 6. Stop

Press `Ctrl+C` in the Streamlit terminal. To remove the AWS stack after the event:

```bash
infra/teardown.sh
```
