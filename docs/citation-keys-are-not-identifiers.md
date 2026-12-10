# Citation keys are not identifiers — a stated limitation

Recorded 2026-12-10 from a measurement relayed by pinet (the citing
organisation's tracker, block 2026-12-09T20:31Z). It is not our
measurement, it is a constraint on any claim made by an index of this
kind, and it belongs here rather than being rediscovered.

## The measurement (18.1 M citation rows)

| finding | figure |
|---|---|
| cite keys claimed by more than one case | **7.2 %** (1,088,443 keys) |
| of those, genuinely different cases (not duplicate records) | **83 %** |
| of the genuine ones, one-date pages | **69.7 %** — `540 U.S. 960` alone carries 49 cert denials filed the same day |
| citations found in opinion text with **no row** in the table | **18.7 %** |

## What it means for a tape-reader consumer surface

1. **No rule over the citation string can choose an owner.** The
   disambiguating evidence is the citing sentence, the party name and
   the year — not the key. A lookup that refuses an ambiguous key is
   **correct to refuse**: there is no fact of the matter in the key.
2. **~7 % of keys are ambiguous by construction** and **~19 % of what
   opinions cite is absent from a table-shaped index** (a table records
   what a case is *reported under*, not what opinions cite).

## The honest bound to state, wherever we claim recall or resolution

- **Upper bound on recall:** if the index is keyed by citation string,
  at most ~81 % of in-text citations can be resolved (the 18.7 % gap is
  not a tuning problem).
- **Lower bound on resolution error:** ~7 % of keys can map to more
  than one case, 83 % of those for real reasons, so any single-answer
  resolution carries an irreducible error on the order of several
  percent.

**No amount of naming or indexing work changes either number.** They
are properties of the citation system, not of the index. What can
change them is extraction from the citing text (the other
organisation's re-extraction is in flight) and, for resolution, using
the citing sentence, party and year rather than the key.

This limitation applies to *citation-key* consumers. It does not affect
exact byte matching, placement statistics, or document attribution,
which are keyed by text position and have their own (different)
limitations.

## Supersession convention (append-only)

The 18.7 % above is explicitly the **pre-extraction** figure. When the
citing organisation's re-extraction settles, the corrected number is
appended here as a new dated section that names what it supersedes —
the figure is never silently edited in place, so a reader can see
exactly which measurement produced which claim.
