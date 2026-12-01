# The Nerra welcome series (Dec 2026)

Four emails after someone subscribes to the Nerra Daily email. They lead from
the free shows toward Nerra Personal. **Nothing here sends anything.** The
copy is built by `engine/nerra_welcome_sequence.py`; the operator pastes it
into a Buttondown automation and turns it on.

| Day | Subject | What it does |
|-----|---------|--------------|
| 2 | Start with one show | Four free shows to try, one line each |
| 4 | The whole morning in one episode | The free Nerra Daily podcast, then a short Personal pitch with the sample |
| 7 | Your shows, your order, every morning | The full Personal offer: price, trial, sample, lineup builder, "sign in first" |
| 12 | One question | Asks for a reply; a last pitch to non-members; the end of the series |

Every site link goes through `engine.funnel.newsletter_link` with variant
`welcome_d<day>`, so the pay stage of `api/funnel.json` can credit a
membership to the email that sent the reader to checkout. A paying member
(`personal-paid` tag) sees a thank-you in place of every pitch. The archive copy
(no subscriber) reads like a free reader's copy.

## Rendering the copy

```bash
python -m engine.nerra_welcome_sequence /tmp/welcome --trial-days 7
```

This writes `welcome_d2.html`, `welcome_d4.html`, `welcome_d7.html` and
`welcome_d12.html`. Use `--trial-days` only if the Stripe Payment Link really
has that trial. Use `--trial-days 0` if it has no trial. Then the copy says
"$4.99 a month" and promises nothing free.

## Setting up the automation (operator)

1. Check the trial in Stripe: Payment Links, Personal, "Include a free trial".
   It must match `--trial-days`.
2. Buttondown: Automations, New, trigger "subscriber confirmed".
3. Add four "send email" steps with delays of 2, 4, 7 and 12 days after
   confirmation. Each step gets the subject and the body from the matching
   file (Buttondown's HTML editor).
4. Send each one to yourself as a test, as a free subscriber and again with
   the `personal-paid` tag, before turning the automation on.

The subscribers who joined before the automation do not get the series. That
is deliberate: sending to the existing list is an operator decision.
