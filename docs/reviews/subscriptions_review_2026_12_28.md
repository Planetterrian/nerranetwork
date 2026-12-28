# Nerra Personal and sign-ups review: Dec 28 2026

Patrick's ask: another thorough review of Nerra subscriptions, and
improvements based on it. Read as the paid membership first (join page, trial,
checkout, My Nerra, cancelling), then the free sign-ups.

Two passes the same day. The first shipped as #2065 and #2067. This one covers
what the live services showed once those were in place.

Read: both paths end to end in code; the live Stripe setup (dry runs of
"Stripe: Personal trial without a card"); what the live account Worker has set,
as yes or no; its storage and a week of its requests, as counts; the email
list, as counts; the private batch repository's runs; GA4. Every sign-up form
was driven in a browser at phone and desktop size with the server mocked.

## Determination

**The forms work. Several things they promised had never happened**, and nothing
said so, because each failure was quiet: a hidden button, a skipped step, a
line on a page.

| What a listener was told | What happened | Since |
|---|---|---|
| "Manage plan & billing" on My Nerra | It never worked. The account Worker had no Stripe key; the operator list said it had. A member could change or cancel at link.com, where Stripe sells the plan, but My Nerra did not say so | September |
| "Build your edition minutes after joining" | It never did. The Worker had no token to start a build, so the first edition came with the next scheduled one | September |
| Nothing, when a payment failed | A renewal had failed for one of the two members. Nothing we send said so, to them or to us | always |
| "Your first one arrives Sunday morning" (the free edition) | Made for nobody. It needs an address a sign-in link has reached, and no free reader had ever opened one | Dec 15 |
| "You're on the list", to an address that had unsubscribed | No email would ever come. Nobody on the list is in that state today | always |
| Nothing, after subscribing on Buttondown's own page | No email either: the email goes to tags and that page gives none. One confirmed reader without a tag has had nothing since October | Nov 1 |
| (our own numbers) "8 free accounts" | None: no free reader had ever signed in. It was the email list minus the members | September |

Two more ran in the background. The nightly step that keeps members' email tags
right had skipped itself every night since Nov 1, because it asked for a token
this repository does not hold. And a second sign-up looked its address up with a
filter Buttondown does not have, so the new tags went to the first record on the
list, not to the reader.

## What changed

**First pass** (#2065, #2067): one reminder three days before a trial ends; the
thank-you page after checkout; the end date of a cancellation; "no card needed"
on the join page.

**Second pass:**

1. *The Worker gets its keys from the deploy.* `scripts/ensure_account_worker.py`
   runs after every gallery deploy, copies the two missing keys from this
   repository's secrets, and asks the live Worker what it has. The daily audit
   now fails when billing, sign-in or sign-up is broken.
2. *Nerra's own billing page.* The Stripe account is shared with another
   business, whose plans the default page also offers, and a plan switch there
   ends a free trial. Ours has our two plans and keeps the trial.
3. *Memberships are read back from Stripe*, nightly and when My Nerra opens, so
   a missed event no longer leaves a membership wrong. A failed payment is told
   once, by email and on the page, with the button that fixes it. Stripe
   charging for a membership nobody has here is an audit failure.
4. *Three faults of the first pass, found before they reached anybody:* a card
   added on the billing page was not seen, because Stripe saves it on the
   customer; a reminder that could not be sent was lost; a trial with a card got
   no reminder at all.
5. *The free Sunday edition asks for the step that is missing.* The welcome
   email's links sign the reader in, My Nerra asks for the link instead of
   promising an edition, and the feed can be added at once, opening with a
   sample.
6. *Sign-ups.* Exact look-ups; a way back for an address that had unsubscribed
   (Buttondown asks it to confirm); readers from Buttondown's own page are
   adopted every night; The DP Pod's form is ours now, not Buttondown's.
7. *No workflow exports the email list.* One could upload it as a file on a
   public repository. None of its files is left there.

## The numbers

Counts on Dec 27 and 28.

- Members: 2, one of them past due; US$4.99 a month coming in, down from
  US$13.98. No trial running.
- Email list: 17 on file, 10 confirmed. 9 get Nerra Daily and 5 of them have
  opened one. The other 7 came in December from Buttondown's own page and look
  like bots.
- The last seven sends: 57 deliveries, 26 opens, 1 click, nobody left.
- The site in 28 days: about 7,100 sessions, 48 of them engaged. Most of the
  rest is automated: `personal-interest.html` alone had 1,140 sessions, all of
  which left at once. 1 sign-up, no checkout started.
- The same month: 18,377 podcast downloads and about 72,600 YouTube views
  across the three channels.

**So the limit is how many people reach a form, not the forms.** The audience is
in podcast apps and on YouTube, and about 48 visits a month to the site are
real ones. The next gain is there: what the shows and the videos ask for, and
where that lands. It is outside this pass.

## The first day live

The second pass merged as #2075 on Dec 28 at 09:14 UTC. Read until 17:40 UTC:

- The deploy gave the account Worker both keys and made Nerra's billing page.
- The first nightly billing check read both memberships back from Stripe,
  corrected one, and sent one failed-payment email. Nobody is charged without a
  membership here.
- The confirmed reader without a tag gets Nerra Daily from the next morning on.
- Two people signed up, both in a browser on the site, and both were sent the
  welcome email whose links sign them in. The rest of December had brought six.
  Neither had opened a link yet, so there is still no free account.
- 1,700 requests to the Worker, no error.

## Not verified

- Nobody has opened the billing page, switched plans on it, or deleted an
  account that has a membership. What the key may do was checked live: open the
  page, read a membership and its card, cancel, and make the page. Stripe's
  documentation says its billing page serves plans sold the way ours are
  (Managed Payments).
- Buttondown's "ask to confirm" and "subscribe again" are written from its
  documentation and have not been tried on a live address.
- Whether Stripe also emails a member about a failed payment, and what it does
  after its last try. Both are settings for the whole shared account, and
  neither can be read from here.
- Whether a member who left can start another free trial.
- Purchases in the iPhone app; its own thread covers them.

Open items for Patrick: `docs/outstanding.md`, "Dec 28 2026: Nerra Personal
subscriptions and sign-ups". Readout Jan 25: `subscriptions-review-2026-12-28`
in `docs/experiments.yaml`.
