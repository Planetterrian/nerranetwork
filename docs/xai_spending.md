# Where the xAI money goes (Dec 28 2026)

Every show, rehearsal, bench, probe, Mira room and the Producer inbox spend
from ONE prepaid xAI balance. On Dec 28 it ran dry at 12:47 UTC and the shows
that had not run yet were lost.

## What was measured

| | December 1-28 |
|---|---|
| Automatic top-ups (Gmail receipts) | 62, **$1,550** (61 x $25, one $50) |
| November, whole month | 35, $875 |
| Committed credit files (`digests/*/credit_usage_2026-12*.json`) | **$402.50** |

The credit files by service: images $93, text $88, search $83, TTS $62,
Mira's Voice Agent $50, translated tracks $29, motion $28. Before Dec 22 they
left out reasoning tokens (`engine.tracking.billed_usage`); from Dec 22 on that
was a quarter of the recorded cost, so the files missed roughly $60-90 earlier
in the month.

## Where the gap is

Top-ups land when the balance falls under the trigger, so they follow spending
within a day. Matched against the Actions runs of each day:

- **Six testing days took $925 of the $1,550** while their credit files
  recorded about $120: Dec 1 (41 branch rehearsals, 35 extra main runs, 20 Mira
  rehearsal runs; 12 top-ups, $300), Dec 7 (38 branch rehearsals; $125),
  Dec 26-27 (208 Nerra Voices rehearsal and bench runs; $225), Dec 28 (44 bench
  runs, 46 video runs, 15 rehearsals; $100 before the stop) and Dec 16
  ($175, with nothing unusual in this repository: unexplained, most likely the
  private Nerra Personal batch or a use of the key outside the repo).
- **The 22 quiet days took $600** against about $275 recorded: about $15 a day
  that no file records. Part is the reasoning undercount; the rest is work that
  writes no credit file (the Producer inbox, 48 runs a day on `grok-latest`;
  application screening, hourly; the topic and curriculum restocks; interview
  prep; the Nerra Personal batch).

Rehearsals, benches and probes commit nothing, so nothing counted them and
nothing stopped them. That is most of what the console shows as text tokens.

## What changed (this pass)

- `scripts/xai_test_budget.py`: every workflow that spends credit on a test
  (run-show and render-video rehearsals and test runs, branch runs, the four
  writer benches, the scene bench, every Nerra Voices rehearsal tier, the
  Personal rehearsal, the three probes) prices the last 24 hours of testing
  runs from the Actions API and stops once they reach
  `XAI_TEST_BUDGET_DAILY_USD` (default $25), unless dispatched with
  `over_budget: true`. A real episode never runs it.
- No workflow that spends credit starts on a push (scene bench and the three
  probes did).
- Tests spend from `GROK_API_KEY_TESTING` when that secret exists, so the
  console's Usage explorer can split shows from testing by API key.
- `scripts/xai_spend_report.py` (`xai-spend.yml`, nightly): reads xAI's own
  books through the Management API (balance, top-ups this month, dollars by
  API key and by line item) and warns when fewer than three days of credit are
  left. It needs `XAI_MANAGEMENT_KEY` and `XAI_TEAM_ID`; set
  `XAI_MONTHLY_TOPUP_MAX_USD` to the console's monthly maximum.

Prices per testing run are in `scripts/xai_test_budget.py` (measured where the
comment says so, estimated otherwise). Correct them from the nightly report.
