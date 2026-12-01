# Builder Center project page

Copy each section below into the matching field on the Agent Dash submission form. Switch the
**Body** editor to **Markdown** before pasting.

---

## Title

```text
Nine Lives: exactly one rescue boat per household, even when the agent crashes
```

---

## Description

```text
A Strands agent on AWS Lambda durable functions turns duplicated, multilingual disaster help requests into one incident per household. A coordinator approves every dispatch, and nine injected failures per run still end with zero duplicate boats and zero missed families.
```

---

## Body

```markdown
**AI proposes, the database enforces, a human approves.**

## The problem

When a flood overwhelms 911, families post for help on X (Twitter) and Facebook, writing to the
official accounts of the city, emergency management and rescue groups. During Hurricane Harvey,
Houston's 911 centre took about 80,000 calls in 24 hours, ten times a normal day, and some callers
waited up to 72 hours.

The same family posts again and again: in English, then Spanish, through a cousin, with a typo in
the street name. Responders must turn that flood into **one rescue per household**, with too few
boats. Two things go wrong:

- **Two boats go to one house** because a family was counted twice, while another family waits.
- **A house gets nobody** because a post was lost or a system step failed.

## What we built

Nine Lives is a Strands agent that does one useful thing: **it decides which posts are the same
household**, so each household gets exactly one boat.

For each post, the agent:

1. reads the free text (English, Spanish or Vietnamese) and extracts the address, people and dangers;
2. calls a `geocode` tool to locate the address;
3. calls `find_open_incidents` to see who is already waiting nearby;
4. submits one decision: new household, same household, spam, or "unsure, ask a human".

Then fixed rules rank the incidents and pick the nearest free boat, a coordinator approves each
dispatch, and one DynamoDB write sends exactly one boat.

**Why not a database unique constraint?** Because duplicates never share a key. "1420 Bayou Lane",
"1420 calle Bayou", "số 1420 đường Bayou" and "1420 bayu lane" are one family; "1428 Bayou Lane"
next door is another. A constraint sees five households. Deciding which are the same is the agent's
job. Once it has decided, the database enforces it: the incident ID is the key, so a second dispatch
is refused.

## How we built it

| Service | Role |
|---|---|
| **Strands Agents** (open-source SDK) | Agent loop, tools, per-invocation limits; we wrapped the model so every call is checkpointed |
| **Amazon Bedrock** (Claude Haiku 4.5) | Reads messages and decides merges |
| **AWS Lambda durable functions** | Checkpoints every model and tool call, replays after a crash, and suspends on a callback while the coordinator decides, with no compute billed during the wait |
| **Amazon DynamoDB** | Incidents, a dispatch ledger written with a conditional put on the incident ID, and a run log of every attempt |
| **AWS IAM** | One least-privilege role, provisioned with the AWS CLI |

A Streamlit control room shows the tactical map, a live ops feed, the approval queue and a red/green
dispatch ledger.

To prove it, a seeded chaos switch kills the run **nine times**, including right after a boat is
sent and before the step is checkpointed. A naive baseline runs the same agent without durability or
idempotency.

## Results

On AWS with Claude on Bedrock, same seed, nine injected failures per run:

| | Naive baseline | Nine Lives |
|---|:---:|:---:|
| Duplicate boats | 2 | **0** |
| Missed households | 2 | **0** |
| Merge precision / recall | 100% / 79% | **100% / 100%** |
| Model calls paid twice after a crash | 0 | **0** |
| Estimated model cost per run | $0.27 | $0.26 |

Across 20 seeded runs (180 injected failures), Nine Lives sent zero duplicate boats and missed zero
households.

## What we learned

Durable steps run **at least once**. If a step crashes after sending a boat but before its
checkpoint is saved, it runs again on replay. Durability alone does not stop a second boat; the
guarantee has to live in the side effect itself. Durable functions plus an idempotent write together
give **exactly one**.

We also learned that Strands' default concurrent tool executor swallows the durable SDK's suspend
signal, so the agent must use the sequential executor to run correctly inside a durable function.

## What we would build next

Expose the dispatch tool through Amazon Bedrock AgentCore Gateway: AgentCore Policy decides whether a
call may run, and our `exactly_once` wrapper makes sure it runs once.

## Try it

Code, architecture and a step-by-step demo: <REPO_URL>

Live control room: [http://nine-lives-ui-600928842.us-east-1.elb.amazonaws.com/](http://nine-lives-ui-600928842.us-east-1.elb.amazonaws.com/)

All data is synthetic: the fictional town of Calder Bay, with no real people or posts. This is a
hackathon prototype, not a deployed dispatch system.
```

---

## Endpoint or live demo

```text
http://nine-lives-ui-600928842.us-east-1.elb.amazonaws.com/
```

Live control room hosted on AWS (Streamlit, us-east-1).

Demo video (90 seconds): https://github.com/user-attachments/assets/cf043f4a-ed5c-4df7-b1db-1807b3e91f29  
A copy is stored in the repository at `docs/video/nine-lives-rescue-90s.mp4`.
It was recorded from the control room with Streamlit's **⋮ → Record a screencast**, following [DEMO.md](DEMO.md).

---

## Jupyter or SageMaker notebook

Leave blank. It is not required for Agent Dash; the repository and the demo video cover it.

---

## Before you submit

- [ ] Replace `<REPO_URL>` with the public repository link, and open it in a private window to check it.
- [ ] Add 2 to 3 screenshots with the editor's image button (see `docs/screenshots/README.md`):
      the naive versus Nine Lives ledger, the report, and the approval banner.
- [x] Record the demo video (under 2 minutes) and link it in place of `<VIDEO_URL>`.
      Open the link in a private window to check that it plays.
- [ ] Check that no screenshot shows an AWS account ID, an ARN or a callback ID.
- [ ] Submit before the 4:46 PM PST close.
