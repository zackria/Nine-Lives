# Nine Lives vs AgentCore

> **Agent Dash · design decision**
>
> AgentCore runs and governs agents. Nine Lives makes an agent's actions happen exactly once, even when
> the run is killed mid-action: every household gets one rescue unit, never two and never none. These
> are different problems, and for ours Nine Lives is the right tool.

## The answer, in 30 seconds

**"Why not AgentCore?"** Because AgentCore's documentation describes hosting, memory, identity, tool
gateways, policy and observability. It does not claim step-level checkpoint and replay, or
exactly-once side effects.

A crash after a unit is dispatched and before its checkpoint repeats the dispatch on any runtime,
unless the action carries an idempotency key that storage enforces. A crash that loses a pending
approval leaves a household with nobody coming. Nine Lives closes both gaps, proven under seeded
chaos: **180 injected failures, 0 duplicate dispatches, 0 missed households**. It also drops into
AgentCore later, inside the tool.

## The problem: retries repeat actions, and failures lose work

Agents run on infrastructure that retries, and a durable step runs at least once. The Lambda
durable execution SDK's default step mode is literally named `AT_LEAST_ONCE_PER_RETRY`.

If the process dies after a boat is dispatched and before the checkpoint, the step runs again and a
second boat goes to the same address while another family waits. Without durability, the opposite
failure appears: a crashed approval step is simply lost. The guarantee has to live in the action, and
the workflow has to survive the crash.

## Requirement by requirement

What the problem needs, and who provides it.

| Requirement | Nine Lives (Lambda durable functions + DynamoDB) | AgentCore, as documented |
|---|---|---|
| Each household gets exactly one unit, across crash and retry | 🟢 **Built and proven.** The incident's key is the idempotency key, enforced by a DynamoDB conditional put. A repeat dispatch becomes a logged no-op. | 🔴 **Not stated.** No exactly-once or idempotency guarantee for tool side effects in the Runtime docs. You would build the same layer yourself. |
| No household lost when a step fails | 🟢 **Built and proven.** Every model call, tool call, merge and approval is a checkpointed step that retries; 0 missed across 20 seeded runs. | 🔴 **Not stated.** No step-level checkpoint or replay of completed work is described for Runtime. |
| Never pay twice for a finished model call | 🟢 **Built and proven.** Replay reads stored responses: 0 model calls repaid in every chaos run. | 🔴 **Not stated.** |
| Wait for coordinators without paying for compute | 🟢 **Built.** One durable callback per proposal: "waits suspend execution without incurring compute charges." | 🟡 **Partial.** Consumption billing; "CPU scales to zero during I/O wait." The session stays alive while it waits. |
| Approvals can take hours or days | 🟢 **Up to one year.** Durable executions "can execute for up to one year"; ours is configured for 24 h. | 🟡 **Up to 8 h or 14 days.** "Up to 8 hours on microVMs, or up to 14 days on Instances." |
| Reproducible failure testing | 🟢 **Built.** Seeded chaos: 9 failures per run at model, geocode, merge, dispatch and approval steps; 20-seed harness. | 🔵 **Different focus.** Evaluations scores agent quality; fault injection for side effects is not described. |
| Audit trail of every decision and dispatch | 🟢 **Built.** `incidents`, `dispatch-ledger` (one row = one unit sent) and a `run-log` of every message, decision, approval and attempt. | 🔵 **Different focus.** Observability traces runs; Memory holds short- and long-term context. Neither is described as a transactional ledger. |
| Reusable by other builders | 🟢 **One decorator.** `@exactly_once` plus the chaos harness drop onto any Strands tool in three steps. | 🔵 **Platform.** Reuse means adopting the platform. The duplicate-dispatch gap remains. |

## Evidence: same seed, same nine failures, two ledgers

On AWS (Lambda durable functions, DynamoDB, Claude Haiku 4.5 on Amazon Bedrock), seed 9:

| Measure | Naive baseline | Nine Lives |
|---|:---:|:---:|
| Duplicate dispatches | 🔴 **2** | 🟢 **0** |
| Missed households | 🔴 **2** (an elderly man needing insulin, an apartment block) | 🟢 **0** |
| Work dropped by failures | 4 | 0 |
| Merge precision / recall | 100% / 79% | 100% / 100% |
| Model calls repaid on replay | 0 | 0 |
| Estimated model cost per run | $0.27 | $0.26 |

Across 20 seeded runs on the SDK's local durable runner: Nine Lives took **180 injected failures with
0 duplicates and 0 missed**; the naive baseline sent 40 duplicate units and missed 37 households.

## Fair comparison: where AgentCore is the better choice

| Choose AgentCore for | Choose Nine Lives for |
|---|---|
| Managed agent hosting with per-session microVM isolation | An action that must happen exactly once: dispatches, payments, alerts, tickets |
| Inbound and outbound identity and auth (Identity) | Crash-safe progress: no request lost, finished model calls never re-billed |
| Turning APIs and Lambda functions into MCP tools (Gateway) | Human approval that can wait for days with no compute running |
| Deterministic limits on which tool calls may run (Policy) | Proof under failure, not a claim: seeded, reproducible chaos |
| Personalization across sessions (Memory) | |
| Tracing, evaluation and tuning in production | |

## They compose: Policy decides if a call may run; `exactly_once` makes it run once

The pattern is portable because it lives in the tool, not the runtime. A production version could
host the agent on AgentCore and expose `dispatch_unit` through Gateway, with the same idempotency key
and conditional write behind it. That is our "what's next".

```mermaid
flowchart LR
  A["Triage agent<br/>(any runtime: Lambda durable or AgentCore)"] --> P{"AgentCore Policy<br/>may this call run?"}
  P -- "allowed" --> H["Coordinator approval"]
  H --> T["dispatch_unit tool<br/>@exactly_once"]
  T --> K["idempotency key<br/>run + incident id"]
  K --> D[("DynamoDB<br/>conditional put")]
  D -- "first attempt" --> M["one unit sent"]
  D -- "repeat attempt" --> N["logged no-op"]
```

## For judges: the line to use on stage

> "AgentCore gives an agent a home. It doesn't promise that a rescue boat is sent exactly once when
> the agent dies mid-action. We built that promise, killed it nine times to prove it, and every
> household still got exactly one boat."

## Sources

1. [What is Amazon Bedrock AgentCore](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/what-is-bedrock-agentcore.html): service list (Runtime, Memory, Gateway, Identity, Policy, Observability and others)
2. [AgentCore Runtime](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/agents-tools-runtime.html): session limits and microVM isolation
3. [AgentCore pricing](https://aws.amazon.com/bedrock/agentcore/pricing/): consumption billing, CPU scales to zero during I/O wait
4. [Lambda durable functions](https://docs.aws.amazon.com/lambda/latest/dg/durable-functions.html): checkpoint and replay, waits without compute charges, up to one year
5. `aws-durable-execution-sdk-python` 3.1.0 source: `StepSemantics.AT_LEAST_ONCE_PER_RETRY` is the default
6. Nine Lives results: `docs/evidence/aws-bedrock-demo-seed9.json` (AWS, seed 9) and `docs/evidence/local-scripted-chaos-20-seeds.json` (seeds 0–19)

"Not stated" means the cited AgentCore pages do not describe the capability. It does not mean
AgentCore can never be made to do it.
