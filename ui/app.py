"""Nine Lives - Rescue Dispatch Control Room (FR-15, FR-18, FR-19).

AWS-console dark palette, laid out as an operations control room: live command bar with service
status, tactical map of boats and incidents, live ops feed, nine-lives failure counters, side-by-side
naive vs protected scoreboards, approval queue, red/green dispatch ledger and audit trail.

  streamlit run ui/app.py                           # drives the deployed Lambda (reads infra/config.env)
  NINE_LIVES_TARGET=local streamlit run ui/app.py   # offline rehearsal
"""
from __future__ import annotations

import html
import os
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import pydeck as pdk
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "cli"))
from _common import gateway  # noqa: E402  (also puts src/ on sys.path)

from nine_lives.domain.models import Mode, Outcome, RunConfig  # noqa: E402

st.set_page_config(page_title="Nine Lives · Rescue Control Room", page_icon="🛟", layout="wide")

CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Rajdhani:wght@500;600;700&family=Inter:wght@400;500;600&family=JetBrains+Mono:wght@400;500;700&display=swap');
:root {
  --ink: #0B1420; --ink-2: #0F1B2A; --panel: #16212F; --panel-2: #1B2838; --line: #2A3A50; --line-2: #34475F;
  --text: #E3E8EF; --muted: #8D9BAE;
  --orange: #FF9900; --orange-soft: rgba(255,153,0,.14); --blue: #539FE5; --blue-soft: rgba(83,159,229,.14);
  --ok: #3FB950; --ok-soft: rgba(63,185,80,.14); --bad: #FF5D64; --bad-soft: rgba(255,93,100,.15);
  --warn: #F2B134; --warn-soft: rgba(242,177,52,.14);
  --display: 'Rajdhani', 'Arial Narrow', system-ui, sans-serif;
  --body: 'Inter', 'Segoe UI', system-ui, sans-serif;
  --mono: 'JetBrains Mono', ui-monospace, Menlo, monospace;
}
html, body, [class*="css"], .stMarkdown { font-family: var(--body); }
.stApp { background:
  linear-gradient(rgba(83,159,229,.045) 1px, transparent 1px) 0 0/32px 32px,
  linear-gradient(90deg, rgba(83,159,229,.045) 1px, transparent 1px) 0 0/32px 32px,
  radial-gradient(1200px 500px at 50% -10%, rgba(255,153,0,.10), transparent 60%), var(--ink); }
/* Streamlit's fixed top bar is ~3.75rem tall: clear it, and let the grid show through it */
header[data-testid="stHeader"] { background: transparent; }
.block-container { padding-top: 4.25rem; max-width: 1600px; }
[data-testid="stSidebar"] { background: var(--ink-2); border-right: 1px solid var(--line); }
@keyframes pulse { 0%,100% { opacity: 1; box-shadow: 0 0 0 0 rgba(255,153,0,.6); } 50% { opacity: .55; box-shadow: 0 0 0 6px rgba(255,153,0,0); } }
@keyframes blink { 50% { opacity: .35; } }

/* command bar */
.cr-bar { display: grid; grid-template-columns: minmax(0, 1fr) auto; align-items: center; gap: 10px 16px;
  background: linear-gradient(180deg, #1B2838, #131D2A); border: 1px solid var(--line); border-top: 2px solid var(--orange);
  border-radius: 10px; padding: 10px 16px; }
.cr-brand { display: flex; align-items: center; gap: 12px; }
.cr-mark { width: 34px; height: 34px; border-radius: 8px; display: grid; place-items: center; font: 700 1.1rem/1 var(--display);
  color: #0B1420; background: linear-gradient(135deg, #FFB547, #FF9900); box-shadow: 0 0 18px rgba(255,153,0,.35); }
.cr-name { font: 700 1.45rem/1 var(--display); letter-spacing: .04em; text-transform: uppercase; }
.cr-name small { display: block; font: 500 .68rem/1.3 var(--mono); letter-spacing: .16em; color: var(--muted); }
.cr-status { grid-column: 1 / -1; grid-row: 2; display: flex; flex-wrap: wrap; gap: 8px;
  padding-top: 10px; border-top: 1px solid var(--line); }
.cr-brand { min-width: 0; }
.cr-svc { display: flex; align-items: center; gap: 7px; background: var(--ink-2); border: 1px solid var(--line);
  border-radius: 6px; padding: 5px 9px; font: 500 .72rem/1.1 var(--mono); color: var(--text); }
.cr-svc small { color: var(--muted); }
.led { width: 8px; height: 8px; border-radius: 50%; display: inline-block; }
.led.ok { background: var(--ok); box-shadow: 0 0 8px var(--ok); }
.led.warn { background: var(--warn); box-shadow: 0 0 8px var(--warn); }
.led.live { background: var(--orange); animation: pulse 1.6s infinite; }
.cr-clock { font: 700 1.25rem/1 var(--mono); color: var(--orange); letter-spacing: .06em; text-align: right; }
.cr-clock small { display: block; font: 500 .62rem/1.4 var(--mono); color: var(--muted); letter-spacing: .14em; }

/* mission brief */
.cr-brief { margin: 12px 0 4px; display: grid; grid-template-columns: minmax(0, 1.4fr) minmax(0, 1fr); gap: 12px; }
.cr-panel { background: rgba(22,33,47,.92); border: 1px solid var(--line); border-radius: 10px; padding: 14px 16px; min-width: 0; }
.cr-label { font: 600 .68rem/1 var(--mono); letter-spacing: .16em; text-transform: uppercase; color: var(--orange);
  display: flex; align-items: center; gap: 8px; margin-bottom: 8px; }
.cr-label::before { content: ""; width: 10px; height: 2px; background: var(--orange); }
.cr-pitch { font: 700 1.6rem/1.15 var(--display); margin: 0 0 6px; }
.cr-pitch span { color: var(--orange); }
.cr-copy { color: var(--muted); font-size: .92rem; margin: 0; max-width: 72ch; }
.cr-figs { display: grid; grid-template-columns: repeat(3, minmax(0,1fr)); gap: 8px; }
.cr-fig { background: var(--ink-2); border: 1px solid var(--line); border-radius: 8px; padding: 8px 10px; }
.cr-fig b { display: block; font: 700 1.6rem/1 var(--display); color: var(--text); font-variant-numeric: tabular-nums; }
.cr-fig span { font: .72rem/1.3 var(--body); color: var(--muted); }

/* pipeline */
.cr-pipe { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; margin: 10px 0 2px; }
.cr-step { display: flex; align-items: center; gap: 6px; background: var(--panel); border: 1px solid var(--line);
  border-radius: 6px; padding: 6px 9px; font: 600 .8rem/1 var(--display); letter-spacing: .03em; }
.cr-who { font: 600 .6rem/1 var(--mono); padding: 3px 5px; border-radius: 4px; letter-spacing: .06em; }
.cr-who.ai { background: var(--blue-soft); color: var(--blue); } .cr-who.rule { background: rgba(141,155,174,.16); color: #C5CFDC; }
.cr-who.human { background: var(--orange-soft); color: var(--orange); } .cr-who.db { background: var(--ok-soft); color: var(--ok); }
.cr-chev { color: var(--line-2); font-weight: 700; }

/* ops feed */
.cr-feed { display: flex; flex-direction: column; gap: 5px; max-height: 392px; overflow-y: auto; }
.cr-ev { display: grid; grid-template-columns: 22px minmax(0,1fr); gap: 8px; align-items: start; font: .8rem/1.35 var(--mono);
  padding: 6px 8px; border-radius: 6px; background: var(--ink-2); border-left: 3px solid var(--line-2); }
.cr-ev.bad { border-left-color: var(--bad); } .cr-ev.ok { border-left-color: var(--ok); }
.cr-ev.warn { border-left-color: var(--orange); } .cr-ev.info { border-left-color: var(--blue); }
.cr-ev .msg { overflow-wrap: anywhere; } .cr-ev .sub { color: var(--muted); font-size: .72rem; }
.cr-legend { display: flex; flex-wrap: wrap; gap: 12px; font: .72rem/1 var(--mono); color: var(--muted); margin-top: 8px; }
.cr-legend i { display: inline-block; width: 14px; height: 3px; margin-right: 5px; vertical-align: middle; }

/* run console */
.cr-run { border: 1px solid var(--line); border-radius: 10px; padding: 12px 14px; margin-bottom: 10px;
  background: linear-gradient(180deg, rgba(27,40,56,.95), rgba(22,33,47,.95)); }
.cr-run.naive { border-top: 3px solid var(--bad); } .cr-run.safe { border-top: 3px solid var(--ok); }
.cr-run .row { display: flex; justify-content: space-between; align-items: center; gap: 10px; flex-wrap: wrap; }
.cr-run .title { font: 700 1.5rem/1.1 var(--display); letter-spacing: .02em; }
.cr-run .kind { font: 600 .66rem/1 var(--mono); letter-spacing: .14em; text-transform: uppercase; color: var(--muted); }
.cr-run .id { font: .72rem/1.4 var(--mono); color: var(--muted); }
.cr-state { font: 700 .7rem/1 var(--mono); letter-spacing: .1em; padding: 5px 9px; border-radius: 4px; }
.cr-state.run { background: var(--orange-soft); color: var(--orange); animation: blink 1.4s infinite; }
.cr-state.done { background: var(--ok-soft); color: var(--ok); } .cr-state.fail { background: var(--bad-soft); color: var(--bad); }
.cr-lives { display: flex; align-items: center; gap: 4px; margin-top: 10px; font: 600 .68rem/1 var(--mono); color: var(--muted);
  letter-spacing: .08em; }
.cr-life { width: 16px; height: 16px; border-radius: 50%; border: 2px solid var(--line-2); }
.cr-life.spent { background: var(--orange); border-color: var(--orange); box-shadow: 0 0 8px rgba(255,153,0,.6); }
.cr-lives .verdict { margin-left: 8px; letter-spacing: .04em; }
.cr-lives .verdict.ok { color: var(--ok); } .cr-lives .verdict.bad { color: var(--bad); }

.cr-score { display: grid; grid-template-columns: repeat(4, minmax(0,1fr)); gap: 8px; margin: 10px 0; }
.cr-tile { background: var(--ink-2); border: 1px solid var(--line); border-radius: 8px; padding: 10px 12px; }
.cr-tile .v { font: 700 2.2rem/1 var(--display); font-variant-numeric: tabular-nums; }
.cr-tile .l { font: 600 .64rem/1.3 var(--mono); letter-spacing: .1em; text-transform: uppercase; color: var(--muted); margin-top: 6px; }
.cr-tile.bad { border-color: rgba(255,93,100,.6); background: var(--bad-soft); } .cr-tile.bad .v { color: var(--bad); }
.cr-tile.ok { border-color: rgba(63,185,80,.5); background: var(--ok-soft); } .cr-tile.ok .v { color: var(--ok); }
.cr-tile.info .v { color: var(--blue); }

.cr-sec { font: 600 .68rem/1 var(--mono); letter-spacing: .14em; text-transform: uppercase; color: var(--muted); margin: 14px 0 8px; }
.cr-alert { border-radius: 8px; padding: 10px 12px; margin: 6px 0 8px; font-size: .88rem; border: 1px solid; display: flex; gap: 10px; align-items: center; }
.cr-alert.wait { background: var(--blue-soft); border-color: rgba(83,159,229,.5); color: #CFE3F8; }
.cr-alert.burn { background: var(--orange-soft); border-color: rgba(255,153,0,.5); color: #FFE2B8; }
.cr-card { background: var(--ink-2); border: 1px solid var(--line); border-left: 4px solid var(--blue); border-radius: 8px; padding: 8px 10px; }
.cr-card.p-critical { border-left-color: var(--bad); } .cr-card.p-high { border-left-color: var(--orange); }
.cr-card .top { display: flex; justify-content: space-between; gap: 8px; font: 700 1rem/1.2 var(--display); letter-spacing: .02em; }
.cr-card .prio { font: 700 .7rem/1 var(--mono); color: var(--muted); }
.cr-card .sum { color: var(--muted); font-size: .82rem; margin-top: 3px; }

.cr-msgs { display: grid; grid-template-columns: repeat(auto-fill, minmax(250px, 1fr)); gap: 6px; }
.cr-msg { background: var(--panel); border: 1px solid var(--line); border-radius: 8px; padding: 8px 10px; min-width: 0; }
.cr-msg .h { display: flex; justify-content: space-between; font: 500 .68rem/1 var(--mono); color: var(--muted); }
.cr-msg .t { font-size: .84rem; margin-top: 5px; overflow-wrap: anywhere; }
.cr-foot { color: var(--muted); font: .72rem/1.5 var(--mono); text-align: center; margin-top: 26px; letter-spacing: .04em; }
div[data-testid="stExpander"] { background: rgba(22,33,47,.92); border: 1px solid var(--line); border-radius: 10px; }
/* head-to-head scoreline (always visible) */
.cr-line { display: grid; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr)); gap: 8px; margin: 10px 0 4px; }
.cr-side { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; background: rgba(22,33,47,.92);
  border: 1px solid var(--line); border-left: 4px solid var(--line-2); border-radius: 8px; padding: 8px 12px; }
.cr-side.naive { border-left-color: var(--bad); } .cr-side.safe { border-left-color: var(--ok); }
.cr-side .who { font: 700 1.05rem/1 var(--display); letter-spacing: .02em; min-width: 118px; }
.cr-side .chip { font: 600 .72rem/1 var(--mono); padding: 5px 8px; border-radius: 4px; background: var(--ink-2);
  border: 1px solid var(--line); color: var(--muted); }
.cr-side .chip b { color: var(--text); margin-left: 4px; }
.cr-side .chip.bad b { color: var(--bad); } .cr-side .chip.ok b { color: var(--ok); }
.cr-side .chip.wait { color: var(--orange); border-color: rgba(255,153,0,.45); }

/* tabs restyled as console sections */
div[data-baseweb="tab-list"] { gap: 4px; border-bottom: 1px solid var(--line); margin-top: 6px; }
button[data-baseweb="tab"] { background: var(--panel); border: 1px solid var(--line); border-bottom: none;
  border-radius: 8px 8px 0 0; padding: 8px 14px; }
button[data-baseweb="tab"] p { font: 600 .82rem/1 var(--mono); letter-spacing: .06em; text-transform: uppercase; }
button[data-baseweb="tab"][aria-selected="true"] { background: linear-gradient(180deg, rgba(255,153,0,.18), var(--panel));
  border-color: rgba(255,153,0,.55); }
button[data-baseweb="tab"][aria-selected="true"] p { color: var(--orange); }
div[data-baseweb="tab-highlight"] { background-color: var(--orange); }
.cr-colhead { font: 700 1.1rem/1 var(--display); letter-spacing: .03em; margin: 4px 0 8px; display: flex; gap: 8px; align-items: center; }
.cr-colhead .dot { width: 9px; height: 9px; border-radius: 50%; }
.cr-empty { color: var(--muted); font: .85rem/1.5 var(--mono); padding: 18px; border: 1px dashed var(--line-2);
  border-radius: 8px; text-align: center; }
@media (max-width: 900px) { .cr-brief { grid-template-columns: 1fr; } .cr-score { grid-template-columns: repeat(2, minmax(0,1fr)); } }
</style>
"""

BAD_ROW = "background-color: rgba(255,93,100,.18); color: #FFD3D5"
GOOD_ROW = "background-color: rgba(63,185,80,.13); color: #D3F5DA"
RGB = {"ok": [63, 185, 80], "pending": [255, 153, 0], "bad": [255, 93, 100], "unit": [83, 159, 229],
       "incident": [227, 232, 239], "held": [141, 155, 174]}
STEPS = [("Messages", "IN", "rule"), ("Extract", "AI", "ai"), ("Geocode", "TOOL", "rule"), ("Merge", "AI", "ai"),
         ("Rank + unit", "RULES", "rule"), ("Approve", "HUMAN", "human"), ("Dispatch once", "DB", "db")]
TERMINAL = {"SUCCEEDED", "FAILED", "TIMED_OUT", "STOPPED"}


@st.cache_resource
def get_gateway(target: str):
    return gateway(target)


def esc(text) -> str:
    return html.escape(str(text))


def majority(values):
    return Counter(values).most_common(1)[0][0] if values else None


def priority_band(priority: int) -> str:
    if priority >= 70:
        return "critical"
    if priority >= 50:
        return "high"
    return "medium"


# ---------------------------------------------------------------- command bar and brief
def command_bar(gw, target: str) -> None:
    c = gw.container
    model = c.settings.model_id if c.settings.model == "bedrock" else "scripted model"
    aws = target == "aws"
    services = [
        ("Lambda durable", c.settings.region if aws else "local runner", "ok"),
        ("DynamoDB", "3 tables" if aws else "in-memory", "ok"),
        ("Bedrock", model.split(".")[-1][:28], "ok" if c.settings.model == "bedrock" else "warn"),
        ("Strands Agents", "triage agent", "ok"),
    ]
    svc = "".join(f'<span class="cr-svc"><i class="led {s}"></i>{esc(n)} <small>{esc(d)}</small></span>'
                  for n, d, s in services)
    now = datetime.now(timezone.utc)
    st.markdown(f"""
<div class="cr-bar">
  <div class="cr-brand"><div class="cr-mark">9</div>
    <div class="cr-name">Nine Lives · Rescue Control<small>CALDER BAY FLOOD · DISPATCH OPERATIONS</small></div></div>
  <div class="cr-status"><span class="cr-svc"><i class="led live"></i>LIVE</span>{svc}</div>
  <div class="cr-clock">{now:%H:%M:%S}<small>UTC · {now:%a %d %b %Y}</small></div>
</div>""", unsafe_allow_html=True)


def mission_brief(gw) -> None:
    c = gw.container
    units = c.units.all()
    st.markdown(f"""
<div class="cr-brief">
  <div class="cr-panel"><div class="cr-label">Mission brief</div>
    <p class="cr-pitch">AI proposes, the database enforces, <span>a human approves.</span></p>
    <p class="cr-copy">911 is overwhelmed. Families post for help online, often the same household in several
    languages. Turn the flood of messages into unique incidents and send exactly one boat to each, even while the
    system is failing.</p></div>
  <div class="cr-panel"><div class="cr-label">Situation</div>
    <div class="cr-figs">
      <div class="cr-fig"><b>{len(c.messages.all())}</b><span>messages in · EN / ES / VI</span></div>
      <div class="cr-fig"><b>{len(units)}</b><span>rescue units · {sum(u.capacity for u in units)} trips</span></div>
      <div class="cr-fig"><b>9</b><span>injected failures per run</span></div>
    </div></div>
</div>""", unsafe_allow_html=True)
    steps = []
    for i, (name, who, cls) in enumerate(STEPS):
        if i:
            steps.append('<span class="cr-chev">›</span>')
        steps.append(f'<span class="cr-step"><span class="cr-who {cls}">{who}</span>{name}</span>')
    st.markdown(f'<div class="cr-pipe">{"".join(steps)}</div>', unsafe_allow_html=True)


# ---------------------------------------------------------------- tactical map and ops feed
def incident_states(gw, run_id: str) -> dict[str, str]:
    """incident id -> ok | pending | bad | held, for map colouring."""
    states = {p["incident_id"]: "pending" for p in gw.proposals(run_id) if p.get("unit_id")}
    for e in gw.events(run_id):
        if e.step.startswith("approval-decision:") and e.outcome in (Outcome.REJECTED, Outcome.ESCALATED):
            states[e.subject] = "held"
    counts = Counter(r.incident_id for r in gw.ledger(run_id))
    for iid, n in counts.items():
        states[iid] = "bad" if n > 1 else "ok"
    return states


def tactical_map(gw, run_id: str | None) -> None:
    c = gw.container
    units = {u.unit_id: u for u in c.units.all()}
    incidents = {i.incident_id: i for i in gw.incidents(run_id)} if run_id else {}
    states = incident_states(gw, run_id) if run_id else {}
    proposals = {p["incident_id"]: p for p in gw.proposals(run_id)} if run_id else {}
    routes = [{"from": [units[p["unit_id"]].lon, units[p["unit_id"]].lat], "to": [incidents[iid].lon, incidents[iid].lat],
               "color": RGB[states.get(iid, "pending")]}
              for iid, p in proposals.items() if p.get("unit_id") in units and iid in incidents]
    dots = [{"lon": i.lon, "lat": i.lat, "color": RGB[states.get(i.incident_id, "incident")], "r": 70,
             "label": f"{i.incident_id} · {i.location_text}"} for i in incidents.values()]
    dots += [{"lon": u.lon, "lat": u.lat, "color": RGB["unit"], "r": 110, "label": f"{u.unit_id} · {u.name}"}
             for u in units.values()]
    layers = [
        pdk.Layer("ArcLayer", routes, get_source_position="from", get_target_position="to",
                  get_source_color="color", get_target_color="color", get_width=3, get_height=0.3),
        pdk.Layer("ScatterplotLayer", dots, get_position=["lon", "lat"], get_fill_color="color",
                  get_radius="r", radius_min_pixels=4, pickable=True, stroked=True, get_line_color=[11, 20, 32],
                  line_width_min_pixels=1),
    ]
    view = pdk.ViewState(latitude=29.764, longitude=-95.367, zoom=12.6, pitch=40, bearing=-12)
    st.pydeck_chart(pdk.Deck(layers=layers, initial_view_state=view, map_style=pdk.map_styles.CARTO_DARK,
                             tooltip={"text": "{label}"}), height=392)
    st.markdown('<div class="cr-legend"><span><i style="background:#3FB950"></i>dispatched once</span>'
                '<span><i style="background:#FF9900"></i>awaiting approval</span>'
                '<span><i style="background:#FF5D64"></i>duplicate unit</span>'
                '<span><i style="background:#539FE5"></i>rescue unit</span></div>', unsafe_allow_html=True)


FEED = {  # step prefix -> outcome -> (icon, tone, text)
    "chaos:": {Outcome.CHAOS: ("💥", "bad", "Injected failure at {point}")},
    "dispatch:": {Outcome.APPLIED: ("🚤", "ok", "Unit dispatched to {subject}"),
                  Outcome.DEDUPLICATED: ("🛡", "ok", "Duplicate dispatch blocked for {subject}")},
    "decision:": {Outcome.APPLIED: ("🧭", "info", "{subject} merged into {incident}"),
                  Outcome.DEDUPLICATED: ("🛡", "ok", "Retried merge for {subject} was a no-op"),
                  Outcome.REVIEW: ("👤", "warn", "{subject} sent to human review"),
                  Outcome.SPAM: ("🗑", "info", "{subject} marked not a rescue request")},
    "approval-request:": {Outcome.PENDING_APPROVAL: ("⏸", "warn", "{subject} awaiting coordinator")},
    "approval-decision:": {Outcome.APPROVED: ("✅", "ok", "{subject} approved"),
                           Outcome.REJECTED: ("⛔", "bad", "{subject} rejected by coordinator"),
                           Outcome.ESCALATED: ("⚠️", "warn", "{subject} escalated: no answer in time")},
    "failure:": {Outcome.FAILED: ("❌", "bad", "Work dropped: {point}"),
                 Outcome.ESCALATED: ("⚠️", "warn", "Escalated: {point}")},
}


def feed_line(e) -> tuple[str, str, str] | None:
    for prefix, outcomes in FEED.items():
        if e.step.startswith(prefix) and e.outcome in outcomes:
            icon, tone, text = outcomes[e.outcome]
            return icon, tone, text.format(point=e.step[len(prefix):], subject=e.subject,
                                           incident=e.extra.get("incident_id", ""))
    return None


def ops_feed(gw, run_id: str | None) -> None:
    lines = [x for x in (feed_line(e) for e in (gw.events(run_id) if run_id else [])) if x][-40:]
    if not lines:
        st.markdown('<div class="cr-feed"><div class="cr-ev info"><span>📡</span><span class="msg">Standing by. '
                    'Start a run from the sidebar.</span></div></div>', unsafe_allow_html=True)
        return
    rows = "".join(f'<div class="cr-ev {tone}"><span>{icon}</span><span class="msg">{esc(text)}</span></div>'
                   for icon, tone, text in reversed(lines))
    st.markdown(f'<div class="cr-feed">{rows}</div>', unsafe_allow_html=True)


# ---------------------------------------------------------------- run consoles
def run_header(run_id: str, status: str, protected: bool, r) -> None:
    state = "run"
    if status in TERMINAL:
        state = "done" if status == "SUCCEEDED" else "fail"
    kind, title, cls = (("Durable + idempotent", "Nine Lives", "safe") if protected
                        else ("No checkpoints · no idempotency", "Naive baseline", "naive"))
    lives = "".join(f'<span class="cr-life{" spent" if i < r.chaos_fired else ""}"></span>' for i in range(9))
    harmed = r.duplicate_dispatches + len(r.missed_incidents)
    verdict = ('<span class="verdict ok">0 households harmed</span>' if not harmed
               else f'<span class="verdict bad">{harmed} households harmed</span>')
    st.markdown(f"""
<div class="cr-run {cls}">
  <div class="row"><div><div class="kind">{kind}</div><div class="title">{title}</div></div>
    <span class="cr-state {state}">{esc(status)}</span></div>
  <div class="id">{esc(run_id)}</div>
  <div class="cr-lives">LIVES SPENT {r.chaos_fired}/9 {lives}{verdict}</div>
</div>""", unsafe_allow_html=True)


def scoreboard(r) -> None:
    missed = len(r.missed_incidents)
    tiles = [(r.duplicate_dispatches, "Duplicate boats", "bad" if r.duplicate_dispatches else "ok"),
             (missed, "Missed households", "bad" if missed else "ok"),
             (f"{r.incidents_found}/{r.true_incidents}", "Incidents found", "info"),
             (r.dispatch_rows, "Units sent", "info")]
    st.markdown('<div class="cr-score">' + "".join(
        f'<div class="cr-tile {tone}"><div class="v">{esc(v)}</div><div class="l">{label}</div></div>'
        for v, label, tone in tiles) + "</div>", unsafe_allow_html=True)


def approvals_panel(gw, run_id: str, protected: bool) -> None:
    pending = gw.pending_approvals(run_id)
    if not pending:
        return
    if protected:
        alert = ('wait', '⏸', 'suspended on durable callbacks. No compute is billed while you decide.')
    else:
        alert = ('burn', '⏳', 'blocked and polling. Compute is billed for every second of the wait.')
    st.markdown(f'<div class="cr-alert {alert[0]}"><span>{alert[1]}</span><span><b>{len(pending)} dispatches '
                f'awaiting approval.</b> Run is {alert[2]}</span></div>', unsafe_allow_html=True)
    if st.button(f"Approve all {len(pending)}", key=f"all-{run_id}", type="primary", width="stretch"):
        gw.approve_all(run_id, True, approver="coordinator-ui")
        st.rerun()
    for p in pending:
        card, approve, reject = st.columns([7, 1.4, 1.4], vertical_alignment="center")
        card.markdown(f'<div class="cr-card p-{priority_band(p.priority)}"><div class="top">'
                      f'<span>{esc(p.incident_id)} → {esc(p.unit_id)}</span><span class="prio">P{p.priority}</span></div>'
                      f'<div class="sum">{esc(p.summary)}</div></div>', unsafe_allow_html=True)
        if approve.button("Approve", key=f"a-{p.callback_id}", width="stretch"):
            gw.approve(p.callback_id, True, approver="coordinator-ui")
            st.rerun()
        if reject.button("Reject", key=f"r-{p.callback_id}", width="stretch"):
            gw.approve(p.callback_id, False, approver="coordinator-ui")
            st.rerun()


def ledger_panel(gw, run_id: str, report) -> None:
    labels = gw.container.labels
    incidents = {i.incident_id: i for i in gw.incidents(run_id)}
    household = {iid: majority([labels.get(m) for m in inc.message_ids]) for iid, inc in incidents.items()}
    rows = gw.ledger(run_id)
    per_household = Counter(household.get(r.incident_id) for r in rows)
    data = [{"household": household.get(r.incident_id) or "?", "incident": r.incident_id, "unit": r.unit_id,
             "attempt": r.attempt, "location": incidents[r.incident_id].location_text
             if r.incident_id in incidents else "", "status": "sent"} for r in rows]
    data += [{"household": h, "incident": "-", "unit": "-", "attempt": 0, "location": "nobody was sent",
              "status": "MISSED"} for h in report.missed_incidents]
    st.markdown('<div class="cr-sec">Dispatch ledger</div>', unsafe_allow_html=True)
    df = pd.DataFrame(data)
    if df.empty:
        st.caption("No units dispatched yet.")
        return

    def paint(row, per_household=per_household):
        bad = row["status"] == "MISSED" or per_household[row["household"]] > 1
        return [BAD_ROW if bad else GOOD_ROW] * len(row)
    st.dataframe(df.style.apply(paint, axis=1), hide_index=True, width="stretch")


def report_panel(gw, run_id: str, r) -> None:
    q = st.columns(4)
    q[0].metric("Merge precision", "n/a" if r.merge_precision is None else f"{r.merge_precision:.0%}")
    q[1].metric("Merge recall", "n/a" if r.merge_recall is None else f"{r.merge_recall:.0%}")
    q[2].metric("Assigned correctly", f"{r.assignment_accuracy:.0%}")
    q[3].metric("Human review", r.review_count)
    c = st.columns(4)
    c[0].metric("Model calls", r.model_calls, help=f"repaid on replay: {r.model_calls_repaid}")
    c[1].metric("Tokens in / out", f"{r.tokens_in:,} / {r.tokens_out:,}")
    c[2].metric("Est. cost", "n/a" if r.est_cost_usd is None else f"${r.est_cost_usd:.4f}",
                help="list-price estimate from data/prices.json")
    c[3].metric("Billed duration", "n/a" if r.billed_duration_ms is None else f"{r.billed_duration_ms / 1000:.1f} s",
                help="sum of Lambda invocation time; local runs have none")
    proposals = gw.proposals(run_id)
    if proposals:
        st.markdown(f'<div class="cr-sec">Incidents ranked by priority · {len(proposals)}</div>', unsafe_allow_html=True)
        st.dataframe(pd.DataFrame([{"incident": p["incident_id"], "priority": p["priority"], "unit": p["unit_id"],
                                    "km": p["distance_km"], "summary": p["summary"]} for p in proposals]),
                     hide_index=True, width="stretch")
    review = gw.review_queue(run_id)
    if review:
        st.markdown(f'<div class="cr-sec">Human review queue · {len(review)}</div>', unsafe_allow_html=True)
        st.dataframe(pd.DataFrame([{"message": e.subject, "reason": e.detail} for e in review]),
                     hide_index=True, width="stretch")


def audit_panel(gw, run_id: str) -> None:
    st.dataframe(pd.DataFrame([{"step": e.step, "outcome": e.outcome.value, "attempt": e.attempt,
                                "subject": e.subject, "tokens": e.tokens_in + e.tokens_out, "detail": e.detail}
                               for e in gw.events(run_id)]), hide_index=True, width="stretch", height=520)


def message_board(gw) -> None:
    messages = gw.container.messages.all()
    st.caption(f"{len(messages)} synthetic messages from the fictional town of Calder Bay, in English, Spanish and "
               "Vietnamese. Ground-truth labels are never shown to the agent.")
    cards = "".join(f'<div class="cr-msg"><div class="h"><span>{esc(m.message_id)} · {esc(m.source)}</span>'
                    f'<span>{esc(m.posted_at[11:16])}Z</span></div><div class="t">{esc(m.text)}</div></div>'
                    for m in messages)
    st.markdown(f'<div class="cr-msgs">{cards}</div>', unsafe_allow_html=True)


# ---------------------------------------------------------------- layout helpers
class RunView:
    """Everything one rerun needs about a run, fetched once and shared by every tab."""

    def __init__(self, gw, run_id: str):
        self.run_id = run_id
        self.protected = not run_id.endswith("naive")
        self.status = gw.status(run_id)
        self.report = gw.report(run_id)
        self.pending = gw.pending_approvals(run_id)
        self.title = "Nine Lives" if self.protected else "Naive baseline"

    @property
    def running(self) -> bool:
        return self.status not in TERMINAL


def scoreline(views: list[RunView]) -> None:
    if not views:
        return
    sides = []
    for v in views:
        r = v.report
        missed = len(r.missed_incidents)
        wait = f'<span class="chip wait">⏸ {len(v.pending)} awaiting approval</span>' if v.pending else ""
        sides.append(
            f'<div class="cr-side {"safe" if v.protected else "naive"}"><span class="who">{v.title}</span>'
            f'<span class="chip">STATUS<b>{esc(v.status)}</b></span>'
            f'<span class="chip">LIVES<b>{r.chaos_fired}/9</b></span>'
            f'<span class="chip {"bad" if r.duplicate_dispatches else "ok"}">DUPLICATES<b>{r.duplicate_dispatches}</b></span>'
            f'<span class="chip {"bad" if missed else "ok"}">MISSED<b>{missed}</b></span>{wait}</div>')
    st.markdown(f'<div class="cr-line">{"".join(sides)}</div>', unsafe_allow_html=True)


def side_by_side(views: list[RunView], render) -> None:
    """Naive on the left, Nine Lives on the right, each column headed by its run."""
    if not views:
        st.markdown('<div class="cr-empty">No runs yet. Start the naive baseline and Nine Lives with the same chaos '
                    'seed from the sidebar.</div>', unsafe_allow_html=True)
        return
    for col, v in zip(st.columns(len(views), gap="large"), views):
        with col:
            colour = "#3FB950" if v.protected else "#FF5D64"
            st.markdown(f'<div class="cr-colhead"><span class="dot" style="background:{colour}"></span>{v.title}'
                        f'</div>', unsafe_allow_html=True)
            render(v)


# ---------------------------------------------------------------- page
st.markdown(CSS, unsafe_allow_html=True)
target = os.environ.get("NINE_LIVES_TARGET", "aws")
gw = get_gateway(target)
st.session_state.setdefault("runs", [])

with st.sidebar:
    st.markdown("### 🛟 Operations")
    seed = st.number_input("Chaos seed", 0, 10_000, 9)
    chaos = st.toggle("Chaos switch: 9 injected failures", value=True)
    stamp = time.strftime("%H%M%S")
    if st.button("▶ Run naive baseline", width="stretch"):
        rid = f"ui-{stamp}-naive"
        gw.start(RunConfig(run_id=rid, mode=Mode.NAIVE, seed=int(seed), chaos=chaos))
        st.session_state.runs.insert(0, rid)
    if st.button("▶ Run Nine Lives", width="stretch", type="primary"):
        rid = f"ui-{stamp}-protected"
        gw.start(RunConfig(run_id=rid, mode=Mode.PROTECTED, seed=int(seed), chaos=chaos))
        st.session_state.runs.insert(0, rid)
    extra = st.text_input("Open existing run id")
    if extra and extra not in st.session_state.runs:
        st.session_state.runs.insert(0, extra)
    auto = st.toggle("Live refresh", value=True)
    st.caption(f"Target: {target}. Run both with the same seed to compare.")

runs = sorted(st.session_state.runs[:2], key=lambda r: not r.endswith("naive"))   # naive left, protected right
views = [RunView(gw, r) for r in runs]
focus = next((v.run_id for v in views if v.protected), runs[0] if runs else None)

command_bar(gw, target)
scoreline(views)

TABS = ["🛰 Overview", "🗺 Tactical map", "✅ Approvals", "📒 Dispatch ledger", "📊 Report", "📨 Messages",
        "🧾 Audit trail"]
overview, tactical, approvals, ledger, report, messages, audit = st.tabs(TABS, key="console_tab", on_change="rerun")

with overview:
    if overview.open:
        mission_brief(gw)

        def overview_column(v: RunView) -> None:
            run_header(v.run_id, v.status, v.protected, v.report)
            scoreboard(v.report)
        side_by_side(views, overview_column)

with tactical:
    if tactical.open:
        map_col, feed_col = st.columns([1.7, 1], gap="medium")
        with map_col:
            st.markdown(f'<div class="cr-label">Tactical map{" · " + esc(focus) if focus else ""}</div>',
                        unsafe_allow_html=True)
            tactical_map(gw, focus)
        with feed_col:
            st.markdown('<div class="cr-label">Ops feed · live</div>', unsafe_allow_html=True)
            ops_feed(gw, focus)

def approvals_column(v: RunView) -> None:
    if v.pending:
        approvals_panel(gw, v.run_id, v.protected)
    else:
        st.markdown('<div class="cr-empty">No dispatches waiting for approval.</div>', unsafe_allow_html=True)


with approvals:
    if approvals.open:
        side_by_side(views, approvals_column)

with ledger:
    if ledger.open:
        side_by_side(views, lambda v: ledger_panel(gw, v.run_id, v.report))

with report:
    if report.open:
        side_by_side(views, lambda v: report_panel(gw, v.run_id, v.report))

with messages:
    if messages.open:
        message_board(gw)

with audit:
    if audit.open:
        side_by_side(views, lambda v: audit_panel(gw, v.run_id))

st.markdown('<div class="cr-foot">SYNTHETIC DATA · FICTIONAL TOWN OF CALDER BAY · HACKATHON PROTOTYPE FOR AGENT DASH AT '
            'AWS re:INVENT 2026 · NOT A REAL DISPATCH SYSTEM · NOT AFFILIATED WITH OR ENDORSED BY AWS</div>',
            unsafe_allow_html=True)

if auto and any(v.running for v in views):
    time.sleep(2)
    st.rerun()
