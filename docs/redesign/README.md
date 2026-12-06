# Redesign in progress: current renders

What the two posters draw on this branch, in the panel's own six inks
(1200 x 1600). Regenerate with:

    PYTHONPATH=. python tools/preview_posters.py docs/redesign

All data is made up. `flight-*` is the tracked-flight poster in its three
phases (`scheduled`, `airborne`, `landed`) plus `estimated` (no live data);
`next-*` is the travel board; `-en` / `-it` is the language; `stress-*` are
the layouts that break first: long names, eight queued flights, a route
across the date line, airports the map does not know, a short hop in Italy.

The map's land is real coastline data: Natural Earth 1:50m land, thinned
to about 24,000 points by `tools/build_land.py` and stored in
`flightframe/render/land.json` (the hand-made sketch that put Rome in the
sea is gone). Its styling is unchanged and still open: paper land with a
2.4 px ink outline on a blue stipple sea. Islands under 0.12 degrees across
are dropped, so airports built on small or reclaimed islands (Hong Kong,
Kansai, Incheon) show as a dot just off the coast.
