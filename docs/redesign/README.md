# Redesign in progress: current renders

What the two posters draw on this branch, in the panel's own six inks
(1200 x 1600). Regenerate with:

    PYTHONPATH=. python tools/preview_posters.py docs/redesign

All data is made up. `flight-*` is the tracked-flight poster in its three
phases (`scheduled`, `airborne`, `landed`) plus `estimated` (no live data);
`next-*` is the travel board; `-en` / `-it` is the language; `stress-*` are
the layouts that break first: long names, eight queued flights, a route
across the date line, airports the map does not know, a short hop in Italy.

Known wrong: the map's land outline is a rough hand-made sketch (see
`stress-flight-landed-short-it.png`, where Rome sits in the sea). It is
being replaced with real coastline data.
