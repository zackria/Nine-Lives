# Nine Lives

<p align="center">
  <img src="docs/images/nine-lives-mascot.png" width="280"
       alt="Nine Lives mascot: an orange rescue cat in a life vest with a radio, holding a tablet where a house, a family and supplies all lead to one rescue boat">
</p>

<p align="center"><b>A Strands Agents rescue-triage agent that does one useful thing:<br>
it turns a flood of duplicated help requests into exactly one rescue boat per household.</b></p>

<p align="center">
  <b>Built with</b> <a href="https://strandsagents.com">Strands Agents</a> · Amazon Bedrock (Claude) ·
  AWS Lambda durable functions · Amazon DynamoDB<br>
  <sub>Built for Agent Dash at AWS re:Invent 2026</sub>
</p>

<p align="center">
  <a href="https://sonarcloud.io/summary/new_code?id=zackria_Nine-Lives"><img src="https://sonarcloud.io/api/project_badges/measure?project=zackria_Nine-Lives&metric=alert_status" alt="Quality Gate Status"></a>
  <a href="https://sonarcloud.io/summary/new_code?id=zackria_Nine-Lives"><img src="https://sonarcloud.io/api/project_badges/measure?project=zackria_Nine-Lives&metric=bugs" alt="Bugs"></a>
  <a href="https://sonarcloud.io/summary/new_code?id=zackria_Nine-Lives"><img src="https://sonarcloud.io/api/project_badges/measure?project=zackria_Nine-Lives&metric=vulnerabilities" alt="Vulnerabilities"></a>
  <a href="https://sonarcloud.io/summary/new_code?id=zackria_Nine-Lives"><img src="https://sonarcloud.io/api/project_badges/measure?project=zackria_Nine-Lives&metric=code_smells" alt="Code Smells"></a>
  <a href="https://sonarcloud.io/summary/new_code?id=zackria_Nine-Lives"><img src="https://sonarcloud.io/api/project_badges/measure?project=zackria_Nine-Lives&metric=coverage" alt="Coverage"></a>
  <a href="https://sonarcloud.io/summary/new_code?id=zackria_Nine-Lives"><img src="https://sonarcloud.io/api/project_badges/measure?project=zackria_Nine-Lives&metric=duplicated_lines_density" alt="Duplicated Lines"></a>
  <a href="https://sonarcloud.io/summary/new_code?id=zackria_Nine-Lives"><img src="https://sonarcloud.io/api/project_badges/measure?project=zackria_Nine-Lives&metric=sqale_rating" alt="Maintainability Rating"></a>
  <a href="https://sonarcloud.io/summary/new_code?id=zackria_Nine-Lives"><img src="https://sonarcloud.io/api/project_badges/measure?project=zackria_Nine-Lives&metric=reliability_rating" alt="Reliability Rating"></a>
  <a href="https://sonarcloud.io/summary/new_code?id=zackria_Nine-Lives"><img src="https://sonarcloud.io/api/project_badges/measure?project=zackria_Nine-Lives&metric=security_rating" alt="Security Rating"></a>
  <a href="https://sonarcloud.io/summary/new_code?id=zackria_Nine-Lives"><img src="https://sonarcloud.io/api/project_badges/measure?project=zackria_Nine-Lives&metric=ncloc" alt="Lines of Code"></a>
</p>

<p align="center"><a href="https://sonarcloud.io/project/overview?id=zackria_Nine-Lives">Code quality on SonarCloud</a> · <a href="https://github.com/zackria/Nine-Lives/blob/main/docs/video/nine-lives-rescue-90s.mp4"><b>Watch the 90-second demo video</b></a></p>

<p align="center"><i>AI proposes, the database enforces, a human approves.</i></p>

<p align="center"><i>Meet our rescue coordinator. On the tablet, every request from one household leads to exactly
one boat. A cat has nine lives, and so does this system: we kill it nine times per run, and every
household still gets exactly one boat.</i></p>

> [!NOTE]
> Synthetic data only: the fictional town of Calder Bay, fictional addresses, no real people or posts.
> This is a hackathon prototype, not a deployed dispatch system, and it does not replace 911 or responders.

## At a glance

> **The problem:** when 911 is overwhelmed in a disaster, families post for help to the social media
> accounts of government agencies and rescue organisations, often many times. Rescuers must turn that flood of repeated, messy posts into **exactly one boat per
> household**. Today, some households get two boats and some get none.

| | |
|---|---|
| **What happens** | 911 lines are flooded (Houston took about 80,000 calls in 24 hours during Hurricane Harvey, ten times normal), so people post on X (Twitter) and Facebook instead, writing to or tagging the official accounts of the city, emergency management, the fire department and rescue groups. Those accounts' inboxes fill up with requests. |
| **Why it is hard** | The same family posts again and again: in English, Spanish or Vietnamese, through a relative, with typos in the address. No two posts look alike, so simple matching cannot tell which posts are the same household. |
| **What goes wrong** | **Two boats to one house** when a family is counted twice, while another waits. **No boat at all** when a post is lost or a system step fails. |
| **The Strands agent** | One useful thing: decide which posts are the same household. For each post, the agent reads the free text in any of three languages, calls a `geocode` tool to locate it, calls `find_open_incidents` to see who is already waiting nearby, then submits one decision: new household, same household, spam, or "unsure, ask a human". |
| **Solution** | The Strands agent groups the messages into one incident per household, fixed rules pick the nearest boat, a coordinator approves, and one database write sends exactly one boat to each household, even when the system crashes. |
| **Proof** | On AWS with Claude on Bedrock, nine failures were injected into each run. The naive version sent 2 duplicate boats and missed 2 families. Nine Lives sent exactly one boat to each of the 12 households. |

## Contents

- [Problem statement](#problem-statement)
- [Solution](#solution)
- [Why a Strands agent](#why-a-strands-agent)
- [Why a database unique constraint is not enough](#why-a-database-unique-constraint-is-not-enough)
- [Why Lambda durable functions](#why-lambda-durable-functions)
- [Who does what](#who-does-what)
- [Results](#results)
- [Architecture](#architecture)
- [How exactly-one dispatch works](#how-exactly-one-dispatch-works)
- [Human approval without compute](#human-approval-without-compute)
- [The naive baseline](#the-naive-baseline)
- [How the chaos works](#how-the-chaos-works)
- [Reuse the wrapper](#reuse-the-wrapper)
- [Run it](#run-it) · [Demo script](DEMO.md)
- [Testing and code coverage](#testing-and-code-coverage)
- [Endpoints and deployment URLs](#endpoints-and-deployment-urls)
- [Bedrock access](#bedrock-access)
- [Safety, privacy and claims](#safety-privacy-and-claims)
- [Security](#security)
- [Repository layout](#repository-layout)

## Problem statement

When a flood or earthquake overwhelms 911, people post for help online. The same family often
posts several times: in English, then Spanish, through a cousin, with a typo in the street name.
Responders have to turn thousands of these messages into **one rescue per household**, with too few
boats.

### Why families turn to X (Twitter) and Facebook

Because in a large disaster, 911 cannot keep up:

- **The lines are flooded.** During Hurricane Harvey, Houston's 911 centre took about **80,000 calls in
  24 hours, against roughly 8,000 on a normal day** ([CNN](https://money.cnn.com/2017/09/01/technology/future/911-tech-harvey/index.html)).
  Callers heard busy signals or waited on hold.
- **The waits are long.** A review of Harvey 911 calls found some people waited **up to 72 hours** for
  help ([Houston Chronicle](https://www.pressreader.com/usa/houston-chronicle-sunday/20180610/281560881493724)).
- **A post keeps working while you wait.** A call needs someone to answer it right now. A post stays
  up, can be shared by relatives and neighbours, and can be seen by volunteer rescuers with boats.
  During Harvey, families and volunteers organised rescues this way
  ([BuzzFeed News](https://www.buzzfeed.com/maryanngeorgantopoulos/houston-social-media-rescue),
  [Route Fifty](https://www.route-fifty.com/digital-government/2017/08/using-twitter-save-newborn-flood/140567/)),
  and after the 2023 Türkiye–Syria earthquake survivors under rubble were located through Twitter
  ([Euronews](https://www.euronews.com/2023/02/10/how-twitter-helped-find-survivors-trapped-beneath-rubble-after-turkeys-earthquakes)).
- **Texts and posts often get through when calls do not.** On a congested network, a short message
  can be sent and retried in the background, while a voice call needs a clear line.

Most of these posts are aimed at the people who can help: they are sent to, or tag, the official X
(Twitter) and Facebook accounts of government agencies (the city, county emergency management, the
fire department) and rescue organisations. **Nine Lives works on what arrives in those accounts.**

The result is a second, unofficial channel that is fast and public, but **messy**: the same family
posts several times, relatives post for them, and posts come in different languages with typos and
missing addresses. Someone has to turn that flood back into one clear request per household. That
is the job Nine Lives does.

### What goes wrong

Two things go wrong:

1. **Two boats go to one household** because the same family was counted twice, while another family waits.
2. **A household is never sent anyone** because a message was lost or a step in the system failed.

This is a real, documented problem. Figures vary by source and year:

| Event | What the sources report |
|---|---|
| Rasuwa–Bhotekoshi glacier flood, Nepal, August 2026 | A glacier collapse sent a debris flow down the Bhote Koshi and Trishuli rivers. About 1,455 people were reported dead and over 5,000 missing in Nepal by early October; figures differ between outlets, and the government is moving to declare 3,915 missing people dead. More than 120 mobile towers were knocked out, and helicopters reached some villages only after 15 days. Over 13,000 people were rescued ([Wikipedia summary](https://en.wikipedia.org/wiki/2026_Nepal%E2%80%93Tibet_floods), [Kathmandu Post](https://kathmandupost.com/national/2026/08/26/major-flood-damages-syabrubesi-hydropower-projects-in-rasuwa), [AFP via TASS](https://tass.com/society/2225373)). |
| Kathmandu Valley floods, Nepal, September 2024 | The heaviest rain in over 50 years killed at least 236 people by early October; about 4,500 people were rescued by security forces and volunteers ([Copernicus](https://global-flood.emergency.copernicus.eu/news/181-floods-and-landslides-in-nepal-late-september-2024/), [NPR](https://www.npr.org/2024/09/29/g-s1-25324/death-toll-in-nepal-flooding-reaches-at-least-100-dozens-still-missing)). |
| Hurricane Harvey, 2017 | Houston 911 took about 80,000 calls in 24 hours, against roughly 8,000 on a normal day; some callers waited up to 72 hours. A Red Cross rescue-request dataset had 7,453 requests left after duplicate, mislocated and empty entries were removed. |
| Türkiye–Syria earthquake, 2023 | Hundreds of thousands of help messages on social media; fake reports and unidentifiable addresses cost time. |
| Henan floods, 2021 | 141,674 help-seeking posts collected in one study. |
| Messy input | A 2025 study found only 41% of posts classified as requests had actionable content. |

**Our goal:** every household that asks for help gets exactly one rescue unit. Never two, never none.
Even when parts of the system fail.

## Solution

Nine Lives handles each batch of messages in five steps:

```mermaid
%%{init: {"theme":"base","themeVariables":{"background":"#ffffff","primaryColor":"#e0f2fe","primaryTextColor":"#0f172a","primaryBorderColor":"#0369a1","secondaryColor":"#fef3c7","tertiaryColor":"#f1f5f9","lineColor":"#64748b","textColor":"#0f172a","noteBkgColor":"#fef3c7","noteTextColor":"#0f172a","noteBorderColor":"#b45309","actorBkg":"#e0f2fe","actorTextColor":"#0f172a","actorBorder":"#0369a1","actorLineColor":"#64748b","signalColor":"#64748b","signalTextColor":"#0f172a","labelBoxBkgColor":"#e0f2fe","labelTextColor":"#0f172a","edgeLabelBackground":"#ffffff","clusterBkg":"#f1f5f9","clusterBorder":"#64748b","attributeBackgroundColorOdd":"#ffffff","attributeBackgroundColorEven":"#f1f5f9"}}}%%
flowchart LR
    A["📨 Messages<br/>messy, repeated,<br/>3 languages"] --> B["🤖 Agent<br/>reads, checks the map,<br/>groups by household"]
    B --> C["📋 Rules<br/>rank by danger,<br/>pick nearest boat"]
    C --> D["👤 Coordinator<br/>approves each<br/>dispatch"]
    D --> E["🚤 Database<br/>sends exactly<br/>one boat"]
```

1. **The agent reads every message** and pulls out the address, how many people, and the dangers
   (trapped, rising water, medical).
2. **It checks the address on a map** and looks at incidents that are already open nearby.
3. **It decides:** new household, same household as an open incident, spam, or "not sure, ask a
   human". Anything uncertain goes to a person; it is never merged silently.
4. **Fixed rules rank the incidents and pick the nearest free boat.** A coordinator approves each one.
5. **One database write sends the boat.** The incident's ID is the key, so a repeat send is refused.

All of this runs inside an AWS Lambda durable function, so a crash at any step resumes where it left
off instead of losing work or repeating it.

## Why a Strands agent

The hard part is **judgement over messy human text**, and that needs an agent, not a script:

- **The messages are free text** in English, Spanish and Vietnamese, with typos ("1420 bayu lane")
  and missing details. Rules and regular expressions break on this; a language model does not.
- **Deciding "same household?" needs facts from tools.** The agent geocodes the address and looks up
  the incidents already open nearby, then decides. That is a tool-using loop, not one model call.
- **It must know when it is unsure.** The agent gives a confidence for every decision; below the
  threshold, the message goes to a human review queue.

[Strands Agents](https://strandsagents.com) gives us exactly what this needs:

| Strands feature | How Nine Lives uses it |
|---|---|
| Agent loop with tools | `geocode`, `find_open_incidents` and `submit_triage` tools; the model decides when to call each |
| Model provider interface | We wrap the Bedrock model so every model call becomes a durable checkpoint |
| Per-invocation limits | Each message is capped at 8 turns and 20,000 tokens |
| Sequential tool executor | Tool calls run in a fixed order, so a replay after a crash is identical |

## Why a database unique constraint is not enough

A unique constraint stops two rows with **the same key**. Our duplicates never share a key. These
four messages are all the same family:

| Message | Text |
|---|---|
| M01 | "HELP water rising fast at **1420 Bayou Lane**, 5 of us on the roof incl 2 kids" |
| M02 | "¡Ayuda! Familia atrapada en el techo, **1420 calle Bayou**, cinco personas con dos niños" |
| M03 | "Cứu với! Gia đình 5 người kẹt trên mái nhà **số 1420 đường Bayou**, có 2 trẻ em" |
| M04 | "my cousin + her kids stuck on roof **1420 bayu lane** pls send boat" |

And this one is **a different family**, next door:

| Message | Text |
|---|---|
| M05 | "Elderly man alone at **1428 Bayou Lane**, water up to his knees inside, needs insulin" |

A constraint on the message text or the address sees **five different households** and sends five
boats. A looser text match might merge 1420 and 1428, and the elderly man is never reached. Deciding
that M01 to M04 are one family and M05 is another is the agent's job.

The database still matters, but only **after** the agent has decided:

| Question | Who answers it |
|---|---|
| Are these messages the same household? | **The agent**: no constraint can, because the keys differ |
| Has a boat already been sent to this incident? | **The database**: a conditional write keyed on the incident ID refuses a second send |
| Was any household lost when a step crashed? | **Lambda durable functions**: a constraint only blocks extra writes; it cannot redo a write that never happened |

So Nine Lives uses each tool for the job it is good at: **AI proposes, the database enforces, a human approves.**

## Why Lambda durable functions

Systems fail mid-task. A durable function saves a checkpoint after every step, and after a crash it
replays from the last checkpoint:

- **Nothing is lost.** A crashed step is retried (up to four attempts); if it still fails, it is
  escalated to a coordinator instead of being silently dropped.
- **Nothing is repeated.** Finished steps, including model calls, are read back from the checkpoint
  instead of being run and paid for again.
- **Waiting is free.** While the coordinator decides, the run is suspended with no compute billed.

Durable steps run **at least once**, so a step can repeat if it crashes after sending a boat but before
its checkpoint is saved. The conditional write on the incident ID turns that repeat into a no-op.
Durability and idempotency together give **exactly one** dispatch.

## Who does what

| Step | Done by | Why |
|---|---|---|
| Read messy multilingual posts; extract location, people, needs, hazards, language, urgency | AI, validated against a fixed schema | Free text in several languages cannot be parsed by rules |
| Decide whether a post is a new incident, the same household, spam or needs a human | AI with tools (geocoder, open-incident lookup) | Same household, different words, spellings and platforms |
| Geocode against the synthetic gazetteer | Tool | Deterministic lookup with a confidence value |
| Priority score | Deterministic rules | Model urgency may only raise a score, never lower it |
| Choose the nearest available unit | Deterministic rule | Auditable and testable |
| Approve a dispatch | Human | Authority over life-safety actions stays with people |
| One dispatch per incident | DynamoDB conditional write | Exact duplicates need no AI |
| Survive failures without repaying finished model calls | Lambda durable execution | Checkpoint and replay |

Below the confidence threshold (0.7), or when a place cannot be located, a message goes to the
**human review queue** and is never merged silently. Invalid model output is retried once, then
reviewed.

## Results

Same chaos seed (9), nine injected failures per run, 30 messages in three languages, 12 true incidents.

### On AWS: Lambda durable functions, DynamoDB and Amazon Bedrock (Claude Haiku 4.5)

| Metric | Naive baseline | Nine Lives |
|---|:---:|:---:|
| Incidents found | 12 of 12 | 12 of 12 |
| Merge precision / recall | 100% / 79% | **100% / 100%** |
| Messages assigned correctly | 97% | **100%** |
| Human review / spam | 3 / 5 | 3 / 5 |
| Work dropped by failures | 4 | **0** |
| Duplicate dispatches | 🔴 **2** | 🟢 **0** |
| Missed households | 🔴 **2** (an elderly man needing insulin, an apartment block) | 🟢 **0** |
| Model calls repaid on replay | 0 | **0** |
| Model calls · tokens in / out | 108 · 193,459 / 15,321 | 107 · 189,961 / 14,654 |
| Estimated model cost (list prices) | $0.27 | $0.26 |
| Billed Lambda duration | 133.9 s | 137.4 s |

Source: [`docs/evidence/aws-bedrock-demo-seed9.json`](docs/evidence/aws-bedrock-demo-seed9.json),
produced by `cli/run_demo.py --target aws`.

### 20 seeded runs (AC-7)

| Mode | Runs | Injected failures | Duplicate dispatches | Missed households |
|---|:---:|:---:|:---:|:---:|
| Nine Lives | 20 | 180 | **0** | **0** |
| Naive baseline | 20 | 172 | 40 | 37 (both failures in 20 of 20 runs) |

Source: [`docs/evidence/local-scripted-chaos-20-seeds.json`](docs/evidence/local-scripted-chaos-20-seeds.json).
This harness ran on the SDK's local durable runner (real checkpoints, retries, replay and callbacks;
in-memory tables) with the deterministic scripted model, which makes merge decisions only from tool
results, never from labels. To repeat it on AWS with Bedrock (about $0.26 per run at list prices):
`cli/chaos_harness.py --target aws --runs 20`.

## Architecture

```mermaid
%%{init: {"theme":"base","themeVariables":{"background":"#ffffff","primaryColor":"#e0f2fe","primaryTextColor":"#0f172a","primaryBorderColor":"#0369a1","secondaryColor":"#fef3c7","tertiaryColor":"#f1f5f9","lineColor":"#64748b","textColor":"#0f172a","noteBkgColor":"#fef3c7","noteTextColor":"#0f172a","noteBorderColor":"#b45309","actorBkg":"#e0f2fe","actorTextColor":"#0f172a","actorBorder":"#0369a1","actorLineColor":"#64748b","signalColor":"#64748b","signalTextColor":"#0f172a","labelBoxBkgColor":"#e0f2fe","labelTextColor":"#0f172a","edgeLabelBackground":"#ffffff","clusterBkg":"#f1f5f9","clusterBorder":"#64748b","attributeBackgroundColorOdd":"#ffffff","attributeBackgroundColorEven":"#f1f5f9"}}}%%
flowchart TB
    coord(["Coordinator"])

    subgraph local["Coordinator laptop"]
        cli["cli/run_demo.py<br/>cli/chaos_harness.py"]
        ui["ui/app.py<br/>Streamlit coordinator page"]
        gw["gateway/"]
    end

    subgraph lambda["Lambda durable function · python3.13 · arm64"]
        wf["TriageDispatchWorkflow"]
        agent["Strands triage agent<br/>one conversation per message"]
        dm["DurableModel<br/>one step per model call"]
        desk["TriageDesk<br/>geocode · lookup · submit"]
        rules["Rules<br/>priority · nearest unit"]
        gate["Approval gate<br/>durable callbacks"]
        eo["ExactlyOnce<br/>incident key"]
    end

    bedrock[("Amazon Bedrock")]
    incidents[("DynamoDB<br/>incidents")]
    ledger[("DynamoDB<br/>dispatch-ledger")]
    runlog[("DynamoDB<br/>run-log")]

    coord --> cli & ui --> gw
    gw -- "Invoke" --> wf
    gw -- "SendDurableExecutionCallbackSuccess" --> gate
    wf --> agent --> dm --> bedrock
    agent -- "tools" --> desk --> incidents
    wf --> rules --> gate --> eo
    eo -- "conditional put" --> ledger
    dm & desk & gate & eo -. "every attempt" .-> runlog
    gw -. "reads" .-> incidents & ledger & runlog

    classDef store fill:#fef3c7,stroke:#b45309,color:#0f172a
    classDef svc fill:#dcfce7,stroke:#15803d,color:#0f172a
    class bedrock,incidents,ledger,runlog store
    class wf,agent,dm,desk,rules,gate,eo svc
```

**Flow:** message batch → extraction → geocode → incident merge → priority rules → unit choice →
dispatch proposal → durable approval wait → idempotent dispatch → ledger and report.

### Layers

Each layer has its own folder, and dependencies point inward. The domain layer imports nothing from
AWS or Strands.

```mermaid
%%{init: {"theme":"base","themeVariables":{"background":"#ffffff","primaryColor":"#e0f2fe","primaryTextColor":"#0f172a","primaryBorderColor":"#0369a1","secondaryColor":"#fef3c7","tertiaryColor":"#f1f5f9","lineColor":"#64748b","textColor":"#0f172a","noteBkgColor":"#fef3c7","noteTextColor":"#0f172a","noteBorderColor":"#b45309","actorBkg":"#e0f2fe","actorTextColor":"#0f172a","actorBorder":"#0369a1","actorLineColor":"#64748b","signalColor":"#64748b","signalTextColor":"#0f172a","labelBoxBkgColor":"#e0f2fe","labelTextColor":"#0f172a","edgeLabelBackground":"#ffffff","clusterBkg":"#f1f5f9","clusterBorder":"#64748b","attributeBackgroundColorOdd":"#ffffff","attributeBackgroundColorEven":"#f1f5f9"}}}%%
flowchart TB
    handlers["handlers/<br/>Lambda entry point and composition root"]
    gateway["gateway/<br/>coordinator side: start, watch, approve"]
    agent["agent/<br/>Strands agent, tools, model wrapper"]
    infra["infrastructure/<br/>DynamoDB, durable SDK, naive baseline, chaos, data"]
    app["application/<br/>triage desk, rules, dispatch, workflow, report"]
    domain["domain/<br/>entities, ports, key strategies"]

    handlers --> agent & infra & app
    gateway --> app
    agent --> app
    infra --> domain
    app --> domain
```

| SOLID | How it shows up |
|---|---|
| **S**ingle responsibility | Tools only adapt; `TriageDesk` validates and records decisions; `DispatchService` only dispatches; `report.py` only aggregates |
| **O**pen/closed | New side effect = new `ExactlyOnce` call; new chaos, priority or unit rule = new class |
| **L**iskov substitution | Protected and naive differ only by injected step runner, key strategy, approval gate and failure policy; in-memory and DynamoDB stores are interchangeable |
| **I**nterface segregation | Small ports: `MessageSource`, `Gazetteer`, `IncidentStore`, `DispatchLedger`, `RunLog`, `StepRunner`, `ApprovalGate`, `TriageAgent` |
| **D**ependency inversion | The application layer depends on ports; `handlers/container.py` injects adapters, and tests use fakes |

### Data model

```mermaid
%%{init: {"theme":"base","themeVariables":{"background":"#ffffff","primaryColor":"#e0f2fe","primaryTextColor":"#0f172a","primaryBorderColor":"#0369a1","secondaryColor":"#fef3c7","tertiaryColor":"#f1f5f9","lineColor":"#64748b","textColor":"#0f172a","noteBkgColor":"#fef3c7","noteTextColor":"#0f172a","noteBorderColor":"#b45309","actorBkg":"#e0f2fe","actorTextColor":"#0f172a","actorBorder":"#0369a1","actorLineColor":"#64748b","signalColor":"#64748b","signalTextColor":"#0f172a","labelBoxBkgColor":"#e0f2fe","labelTextColor":"#0f172a","edgeLabelBackground":"#ffffff","clusterBkg":"#f1f5f9","clusterBorder":"#64748b","attributeBackgroundColorOdd":"#ffffff","attributeBackgroundColorEven":"#f1f5f9"}}}%%
erDiagram
    INCIDENTS {
        string incident_key PK "run + incident id"
        string incident_id "INC-<first message>"
        string place_id
        string location_text
        number lat
        number lon
        map facts "per message: people, hazards, needs, urgency"
        number merge_confidence
    }
    DISPATCH_LEDGER {
        string dispatch_key PK "run + incident id + dispatch"
        string incident_id
        string unit_id
        string approved_by
        number attempt
        string dispatched_at
    }
    RUN_LOG {
        string run_id PK
        string seq "sort key; time-ordered"
        string step
        string outcome
        number attempt
        number tokens_in
        number tokens_out
    }
    INCIDENTS ||--o| DISPATCH_LEDGER : "at most one unit"
    RUN_LOG ||--o{ INCIDENTS : "same run_id"
```

| Table | Key | Write rule |
|---|---|---|
| `nine-lives-incidents` | `incident_key` | Create with `attribute_not_exists`; linking sets one map entry per message, so a repeat changes nothing |
| `nine-lives-dispatch-ledger` | `dispatch_key` (the incident's key) | `attribute_not_exists`: a repeat dispatch fails safely and is logged as a no-op |
| `nine-lives-run-log` | `run_id` + `seq` | Every message, decision, proposal, approval and dispatch attempt; `marker#` rows make chaos fire once |

## How exactly-one dispatch works

A failure injected after the unit was sent, before the step's checkpoint:

```mermaid
%%{init: {"theme":"base","themeVariables":{"background":"#ffffff","primaryColor":"#e0f2fe","primaryTextColor":"#0f172a","primaryBorderColor":"#0369a1","secondaryColor":"#fef3c7","tertiaryColor":"#f1f5f9","lineColor":"#64748b","textColor":"#0f172a","noteBkgColor":"#fef3c7","noteTextColor":"#0f172a","noteBorderColor":"#b45309","actorBkg":"#e0f2fe","actorTextColor":"#0f172a","actorBorder":"#0369a1","actorLineColor":"#64748b","signalColor":"#64748b","signalTextColor":"#0f172a","labelBoxBkgColor":"#e0f2fe","labelTextColor":"#0f172a","edgeLabelBackground":"#ffffff","clusterBkg":"#f1f5f9","clusterBorder":"#64748b","attributeBackgroundColorOdd":"#ffffff","attributeBackgroundColorEven":"#f1f5f9"}}}%%
sequenceDiagram
    autonumber
    participant W as Durable workflow
    participant E as ExactlyOnce
    participant D as dispatch-ledger
    participant C as Checkpoint log

    W->>E: dispatch BOAT-1 to INC-M01 (attempt 1)
    E->>D: conditional put, key = run + INC-M01
    D-->>E: written
    Note over W,C: chaos: crash before the checkpoint is saved
    W->>W: durable retry and replay
    Note over W,C: finished model calls and tool calls come from the checkpoint log
    W->>E: dispatch BOAT-1 to INC-M01 (attempt 2)
    E->>D: conditional put, same key
    D-->>E: ConditionalCheckFailed
    E-->>W: deduplicated (logged no-op)
    W->>C: step checkpointed
```

Incident creation is protected the same way: the incident id comes from the first message that
reported it, so a retried create finds the record already there.

## Human approval without compute

Every proposal gets its own durable callback up front, so coordinators can approve in any order,
from the Streamlit page or the command line.

```mermaid
%%{init: {"theme":"base","themeVariables":{"background":"#ffffff","primaryColor":"#e0f2fe","primaryTextColor":"#0f172a","primaryBorderColor":"#0369a1","secondaryColor":"#fef3c7","tertiaryColor":"#f1f5f9","lineColor":"#64748b","textColor":"#0f172a","noteBkgColor":"#fef3c7","noteTextColor":"#0f172a","noteBorderColor":"#b45309","actorBkg":"#e0f2fe","actorTextColor":"#0f172a","actorBorder":"#0369a1","actorLineColor":"#64748b","signalColor":"#64748b","signalTextColor":"#0f172a","labelBoxBkgColor":"#e0f2fe","labelTextColor":"#0f172a","edgeLabelBackground":"#ffffff","clusterBkg":"#f1f5f9","clusterBorder":"#64748b","attributeBackgroundColorOdd":"#ffffff","attributeBackgroundColorEven":"#f1f5f9"}}}%%
sequenceDiagram
    autonumber
    participant W as Workflow
    participant S as Durable service
    participant C as Coordinator (UI or CLI)
    participant E as ExactlyOnce

    W->>S: create 12 callbacks, one per proposal
    W->>W: log each request with its callback id
    W-->>S: invocation ends, execution suspended
    Note over S: no invocation running, no compute billed
    C->>S: approve or reject each proposal
    S->>W: new invocation, replay to the callbacks
    W->>E: approved: dispatch exactly once. Rejected: logged, nothing sent
```

Unanswered approvals time out into **escalation**; nothing is dispatched without a human (NFR-4).
`cli/evidence.py` reads Lambda's own execution history to show how long the run sat suspended.

## The naive baseline

Naive mode runs the same agent and tools **without durability or idempotency** (FR-10). The
composition root swaps four parts; the workflow code is identical.

| Part | Nine Lives | Naive |
|---|---|---|
| Step runner | Durable steps: checkpoint, replay, retry | No checkpoints; a failure drops the work item |
| Dispatch key | The incident's key | A fresh key per attempt, with a blind "retry on error" |
| Approval wait | Durable callback, suspended | Blocks and polls the run-log, billed for the wait |
| Failure policy | Escalate to a coordinator after retries | Drop and continue |

The result under the same seed: a dispatch that crashed after sending is re-sent (a duplicate), and
an approval that crashed is lost (a missed household).

## How the chaos works

`SeededChaosPolicy` picks **nine points per seed**, named by step kind and occurrence, and each fires
once per run:

| Kind | Count | Fires | What it proves |
|---|:---:|---|---|
| Model call | 2 | Right after the call is checkpointed | Replay reads the stored response: 0 repaid calls |
| Geocode | 1 | After the lookup, before the checkpoint | Tool steps retry safely |
| Merge | 2 | After the incident write, before the checkpoint | A retried create is a logged no-op |
| Dispatch | 2 | After the unit is sent, before the checkpoint | The incident key stops a second unit |
| Approval wait | 2 | After the request, or after the decision is recorded | The decision survives; nobody is missed |

Occurrences are counted outside steps, so they replay identically. The schedule is ranked by
SHA-256 of seed and point: reproducible, and no random number generator is involved.

## Reuse the wrapper

The `exactly_once` wrapper (`application/exactly_once.py`, 73 lines) drops onto any Strands tool in
three steps:

```python
from nine_lives.application.exactly_once import ExactlyOnce, exactly_once
from nine_lives.domain.idempotency import SubjectActionKey

# 1. One guard per run: a key strategy, somewhere to log attempts, and an optional chaos policy.
guard = ExactlyOnce(SubjectActionKey(), run_log)

# 2. Decorate the tool. The wrapper derives a stable key and injects it.
@tool
@exactly_once(guard, action="dispatch", subject_arg="incident_id", run_id=lambda: RUN_ID)
def dispatch_unit(incident_id: str, unit_id: str, *, idempotency_key: str) -> str:
    # 3. Make the sink enforce the key (a conditional put, an Idempotency-Key header, ...).
    #    Raise DuplicateEffect on a repeat; the wrapper turns it into a logged no-op.
    return radio.send(unit_id, incident_id, idempotency_key=idempotency_key)
```

To test it the same way, wrap your model in `DurableModel`, run it with `SeededChaosPolicy`, and
loop over seeds as `cli/chaos_harness.py` does.

## Run it

### Prerequisites

- Python 3.13
- AWS CLI v2, signed in to an account with Lambda durable functions
- Bedrock access to an Anthropic model (see [Bedrock access](#bedrock-access))

### Install

```bash
python3.13 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
```

### Offline rehearsal

```bash
.venv/bin/python -m pytest -q                                # 132 tests, incl. 20 seeded chaos runs
.venv/bin/python cli/run_demo.py --target local --approve auto
.venv/bin/python cli/chaos_harness.py --target local --runs 20
NINE_LIVES_TARGET=local .venv/bin/streamlit run ui/app.py    # coordinator page against the local runner
```

### Deploy and run on AWS

Everything is provisioned with the AWS CLI. The scripts are idempotent, and the account id is never
written to the repo.

```bash
PYTHON=.venv/bin/python infra/deploy.sh                      # 3 tables, IAM role, durable function, alias "live"
.venv/bin/python cli/run_demo.py --target aws                # naive vs protected; prompts to approve (FR-14)
.venv/bin/python cli/chaos_harness.py --target aws --runs 20
.venv/bin/python cli/evidence.py <run_id>                    # suspension proof from execution history
.venv/bin/streamlit run ui/app.py                            # coordinator page
infra/teardown.sh                                            # remove everything
```

| Task | Plain AWS CLI command |
|---|---|
| Start a run | `infra/invoke.sh <run_id> protected 9 true` |
| Show status and audit trail | `infra/status.sh <run_id>` |
| Approve or reject one proposal | `infra/approve.sh <callback_id> approve` or `infra/approve.sh <callback_id> deny` |
| Refresh deployment links | `infra/endpoints.sh` |

## Testing and code coverage

The suite runs entirely offline. `tests/conftest.py` selects the in-memory stores and the scripted
model; the integration tests drive the real durable handler through the SDK's local runner.

| Suite | Tests | Covers | Runtime |
|---|:---:|---|---|
| Unit | 105 | Schema validation, gazetteer, rules, triage desk, dispatch, chaos plan, report metrics, workflow failure branches, durable and naive adapters, scripted model, DynamoDB and Lambda adapters (stubbed clients) | about 2 s |
| Integration | 27 | Full durable runs end to end | about 90 s |

| Criterion | Test |
|---|---|
| AC-1: naive duplicate and missed incident | `test_ac1_naive_duplicates_and_misses` |
| AC-2: one dispatch per true incident | `test_ac2_protected_one_dispatch_per_true_incident` |
| AC-3: multilingual merge, ambiguous to review | `test_ac3_multilingual_near_duplicates_merge_and_ambiguous_go_to_review` |
| AC-4: rejection logged, nothing dispatched | `test_ac4_rejection_is_logged_and_nothing_is_dispatched_for_it` |
| AC-6: a crash does not repay model calls | `test_ac6_crash_does_not_repay_model_calls` |
| AC-7: 20 seeded runs, zero duplicates and missed | `test_ac7_twenty_seeded_runs_zero_duplicates_zero_missed` |
| FR-7: timeout escalates, no dispatch | `test_fr7_unanswered_approvals_time_out_into_escalation` |
| FR-12: every message and attempt logged | `test_fr12_every_message_and_attempt_is_logged` |

```bash
.venv/bin/python -m pytest -q tests/unit                     # fast
.venv/bin/python -m pytest -q -k ac3                         # one criterion
.venv/bin/python -m pytest --cov --cov-report=term           # coverage summary
.venv/bin/python -m pytest --cov --cov-report=xml            # coverage.xml for SonarQube
```

SonarQube imports `coverage.xml`; regenerate it before each scan, and run `sonar-scanner` from the
`Nine Lives/` folder so it picks up `sonar-project.properties`.

| Measure | Value |
|---|---|
| Line and branch coverage | **100%** (1,334 statements, 192 branches) |
| SonarQube | 0 bugs, 0 vulnerabilities, 0 code smells, 0 security hotspots |

## Endpoints and deployment URLs

Every successful `infra/deploy.sh` run overwrites `build/endpoints.md` with an endpoint sheet for
every service: regional API endpoints for Lambda, DynamoDB, Bedrock, CloudWatch Logs and STS; ARNs
and console links for the function, alias, all three tables, both Bedrock inference profiles, the
log group and the IAM role; and the operator commands. It is git-ignored because the ARNs contain
your AWS account id. Refresh it with `infra/endpoints.sh`.

> [!NOTE]
> Deployment does **not** create a public HTTP API, a Lambda function URL or a hosted Streamlit
> site. Every AWS endpoint needs signed requests, and the Streamlit page runs on your machine at
> <http://localhost:8501>.

## Bedrock access

The deployed function calls Claude on Amazon Bedrock. A new account needs the one-time
**Anthropic use case details** form (Bedrock console, *Model access*), submitted by the account
owner; until then every Converse call returns `Model use case details have not been submitted`.
The offline scripted model needs no Bedrock access:

```bash
PYTHON=.venv/bin/python infra/deploy.sh                        # Bedrock (default)
AGENT_MODEL=scripted PYTHON=.venv/bin/python infra/deploy.sh   # infrastructure smoke test, no model calls
```

| Setting | Value |
|---|---|
| Primary model | `us.anthropic.claude-haiku-4-5-20251001-v1:0`, the smallest model that met the merge target |
| Backup model | `us.anthropic.claude-sonnet-4-6` |
| Limits (FR-16) | Each message is one Strands invocation, capped at 8 turns and 20,000 tokens |
| Cost figures | Estimates from list prices in `data/prices.json`; Bedrock pricing may differ |

## Safety, privacy and claims

- **We claim:** the agent proposes and people approve; dispatch is reliable under injected failures;
  merge quality is measured on a labeled synthetic set.
- **We do not claim:** that this replaces responders or 911, that anything is deployed, that cost is
  zero, or that the datapoints apply to every disaster.
- **Data:** all messages, names and addresses are fictional. Ground-truth labels live in
  `data/labels.json` and are used only for scoring, never shown to the agent.
- **Related work** exists (for example ResQConnect and Operation Ditwah); our difference is the
  reliability proof and the human-gated dispatch, not the idea of triage.

## Security

- **Least-privilege role** (`infra/policies/least_privilege.json`): durable checkpoint and state on
  this function; its own log group; put, update and scan on `incidents`; put only on
  `dispatch-ledger`; put and query on `run-log` (query is for the naive baseline's polling); Bedrock
  invoke on the two configured models.
- **No account ids or secrets in the repo.** `deploy.sh` resolves the account at run time, and `build/`
  is git-ignored.

> [!WARNING]
> Durable callback ids encode the function ARN, which includes your account id. Don't screenshot
> them. The Streamlit page never shows them; crop terminal output from `--approve ui` and
> `infra/status.sh`.

## Repository layout

The requirements sketch a flat layout with `template.yaml`. We kept a layered layout (one folder per
layer) and AWS CLI provisioning instead of CloudFormation; the mapping is below.

```text
nine-lives/
├── infra/                   AWS CLI provisioning (instead of template.yaml)
│   ├── config.env           region, names, model
│   ├── policies/            trust policy and least-privilege policy template
│   ├── deploy.sh · package.sh · invoke.sh · approve.sh · status.sh · endpoints.sh · teardown.sh
├── src/nine_lives/
│   ├── domain/              entities, schema, ports, key strategies, geo        (agent/report types)
│   ├── application/         triage_desk, rules, dispatch_service,              (rules.py, report.py,
│   │                        exactly_once, workflow, report, pricing             idempotent.py)
│   ├── infrastructure/      DynamoDB, durable and naive adapters, chaos,        (chaos.py)
│   │                        synthetic data sources
│   ├── agent/               triage agent, tools, DurableModel, scripted model  (agent.py)
│   ├── handlers/            Lambda handler and composition root               (handler.py)
│   └── gateway/             local and AWS coordinator gateways
├── cli/                     run_demo.py · chaos_harness.py · evidence.py
├── ui/app.py                Streamlit control room (coordinator page)
├── data/                    messages.json · labels.json · gazetteer.json · units.json ·
│                            scripted_extractions.json · prices.json
├── tests/                   unit/ · integration/
├── docs/evidence/           run results behind the numbers in this README
├── docs/screenshots/        submission screenshots (see its README)
├── docs/images/             project mascot
├── .streamlit/config.toml   control room theme
├── DEMO.md                  how to run the demo, step by step
└── AGENT_VS_AGENTCORE.md    why this design rather than AgentCore
```
