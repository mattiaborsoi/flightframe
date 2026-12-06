# Redesign in progress: current renders

What the two posters draw on this branch, in the panel's own six inks
(1200 x 1600). Regenerate with:

    PYTHONPATH=. python tools/preview_posters.py docs/redesign

All data is made up. `flight-*` is the tracked-flight poster in its three
phases (`scheduled`, `airborne`, `landed`) plus `estimated` (no live data);
`next-*` is the travel board; `charge-*` is the low-battery poster; `-en` /
`-it` is the language; `stress-*` are the layouts that break first: long
names, eight queued flights, two flights with a gate and nautical miles, a
route across the date line, airports the map does not know, a short hop in
Italy.

These are round 2 of the design. The map's land is real coastline data:
Natural Earth 1:50m land, thinned to about 14,000 points by
`tools/build_land.py` (0.08 degree tolerance, islands with a bounding box
under 0.35 degrees dropped) and stored in `flightframe/render/land.json`.
Airports on the shore or on small or reclaimed islands (Fiumicino, Hong
Kong, Kansai, Incheon) can show as a dot just off the coast.
