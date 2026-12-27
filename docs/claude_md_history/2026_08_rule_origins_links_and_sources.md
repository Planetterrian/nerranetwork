# Where two standing rules came from (July and August 2026)

Moved verbatim from `CLAUDE.md` on December 27, 2026 to keep that file under
its size cap. The rules themselves stay there.

## Funnel links: one module owns every campaign id

Same shape as the titles rule, same cause. Three surfaces each invented
their own scheme and the result was that **nothing the network published
could be joined to anything it measured**: `video_metadata` wrote
`utm_campaign=ep45` with no show slug (every show's episode 45 became
one GA4 row), `ru_dub` linked the bare English homepage with no UTM at
all (@NerraRU — the network's HIGHEST-reach surface at ~25,800
views/30d — was invisible), and Buttondown captured one undifferentiated
`gallery-subscriber` tag. Four live analytics systems, no shared key, so
the July 18 2026 audit's central finding (world-class factory, funnel is
the product gap: 3,900 downloads/30d, 3 subscribers) could not be acted
on.

## Provenance: one module owns the claim ledger

Same shape as the two rules above, discovered Aug 2026: three functions
in `run_show.py` stripped every attribution the model produced (each for
a good reason — Offshore North Ep001 read its sources block ALOUD) while
nothing anywhere verified that an asserted fact traced to anything, so
**fabricated citations were the expected output** — three unrelated
chapters in two published book volumes each cited "a 1962 paper in
*Nature*" for findings actually published elsewhere (Wagner 1960
*Br J Ind Med*; Fryer 1960 *E Afr Agric J*) or nowhere (the Huxley/Aswan
paper does not exist). True facts wearing false provenance: the model
supplied the citation SHAPE, the pipeline deleted the citation, nothing
checked the difference.
