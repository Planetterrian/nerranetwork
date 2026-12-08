# Sponsor and affiliate messages

`engine/sponsors.py` is the slot a booked sponsor fills; bookings live in
`shows/contracts/sponsors.yaml`, which ships empty. It runs beside the
studio's own promotions (`engine/sister_brands.py`), never instead of them.

## What a booking places

| Surface | Where | Link medium |
|---|---|---|
| `podcast` | RSS show notes, after the network's own links and before the sister-brand line | `show_notes` |
| `youtube` | English long-form description, before the sister-brand line and the AI disclosure | `video` |
| `blog` | A panel on the episode page, before the sister-brand panel, link `rel="sponsored"` | `referral` |
| `spoken` | A verbatim read after the closing, before the AI disclosure; also in the reader transcript | none (points to the notes) |

Every one opens with `engine.brand.sponsor_label` for the sponsor's kind:
`sponsor` ("Sponsor", "This episode is sponsored by X.") or `affiliate`
("Affiliate link (Nerra earns a commission if you sign up)"). The booking
supplies the copy, never the label.

## Rules the loader enforces

- Never on The Age of AI, Nerra Daily, or a show that is not `access.mode: public`.
- A booking needs `from`; `until` is inclusive. Lines are keyed by the episode's
  date, so nothing published before `from` changes and the nightly blog rebuild
  leaves older pages alone.
- One sponsor per surface per episode (first live booking in file order).
- Sponsor ids are `[a-z0-9]` and never a studio prefix. A config the loader
  refuses fails CI and, at run time, places nothing (logged, never fatal).
- `spoken` changes the audio (landmine #17): add it only after one rehearsal
  listen (`Run show` with `rehearse: true`).

## Links

Attribution convention v1 with the sponsor in the destination slot
(`engine.funnel.sponsor_link`):
`utm_source=nerra&utm_medium=<medium>&utm_campaign=<id>_x_nerra[_<push>]&utm_content=<show>`.
An affiliate URL keeps its own query (the ref code); a URL that already has
`utm_source` is the partner's own tracked link and is used as given.

## Not covered yet

The Russian dub descriptions, X posts and the Nerra Daily email carry no
sponsor line. Guards: `tests/test_sponsors_2026_12_08.py`.
