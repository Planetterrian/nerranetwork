# MIT's rule scoreboard must refuse to claim what it cannot measure (Aug 20 2026)

Moved verbatim from CLAUDE.md on Dec 28 2026 to keep the file under its size cap; the binding rules stay there.

- **MIT's rule scoreboard must refuse to claim what it cannot measure.**
  It was emitting FIVE identical `RETIREMENT CANDIDATE` verdicts (same 10
  trades, same -0.17% vs +0.43%) because all five rules were stamped on
  exactly the same trades — perfectly collinear, one undivided sample
  reported as five findings — with the disowned pre-era trades as its
  control group. It is now era-scoped, refuses a verdict when the stamped
  rule set never varies, flags collinear rules as ONE piece of evidence,
  requires >=5 trades on BOTH arms, and says "not measurable yet" instead
  of going silent (silence is how the artifacts rode for weeks). Also:
  `_is_trading_rule` keeps production-hygiene lessons — re-teach
  cooldowns, "state the NASDAQ level", the sim's own data-fetch bugs —
  out of the pick prompt, and `_rule_core` dedups on the rule's
  constraint with its scope clause stripped. Guards:
  `TestRuleScoreboardHonesty`, `TestTradingVsPipelineRules`.
