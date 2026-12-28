# The posters, as rendered

What the frame shows, in the panel's own six inks (1200 x 1600).
Regenerate with:

    PYTHONPATH=. python tools/preview_posters.py docs/posters

All data is made up. `next-*` is the travel board; `flight-*` is the
tracked-flight poster in its three phases (`scheduled`, `airborne`,
`landed`) plus `estimated` (no live data); `charge-*` is the low-battery
poster; `-en` / `-it` is the language. `stress-*` are the layouts that
break first: long names, eight listed flights, five flights (the most that
keep the map), two flights with a gate and nautical miles, a route across
the date line, airports the map does not know, a short hop in Italy.

The map's land is real coastline data: Natural Earth 1:50m land, thinned
to about 22,000 points by `tools/build_land.py` (0.04 degree tolerance,
islands with a bounding box under 0.35 degrees dropped) and stored in
`flightframe/render/land.json`. Airports on the shore or on small or
reclaimed islands (Fiumicino, Hong Kong, Kansai, Incheon) can show as a
dot just off the coast.

Country borders are Natural Earth's 1:50m land boundary lines, thinned the
same way by `tools/build_borders.py` into `flightframe/render/borders.json`
and drawn as black dots. A border shorter than 28 pixels at the map's zoom
is left out, so a map of half the world is not a tangle of small states.
