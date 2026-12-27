## Why

The main summary page lists every item, so finding what actually changed in the last run means scanning every row's badge, and comparing one vendor's pricing against the market means opening each item's detail page. Two filters on the list answer both questions directly: "what moved in the latest update?" and "how does this vendor stack up against the cheapest option?"

## What Changes

- Add a **Recently updated** toggle to the `view_terms` page. When on, the list shows only items whose list status is "Updated", the green badge under Latest Price (their latest run stored a new price). Off by default.
- Add a **Source** filter to the `view_terms` page: an "All" choice (default, always present) plus one choice per Source linked to any item currently listed. Choosing a Source:
  - limits the list to items that have that Source configured,
  - shows that Source's own latest known price (and its title) in the Latest Price column in place of the cross-source lowest price,
  - shows a delta beside it: how far that price is above the item's lowest overall price, or a "Lowest" marker when the chosen Source is the lowest,
  - draws the price-history sparkline from the chosen Source's series instead of the winning Source's.
- Both filters are GET parameters, so they are linkable and survive reloads, and they compose with each other and with the existing tag filter. The tag links and "All" link keep the active toggle and Source when switching tags.
- The table's sort column and direction are kept in the URL (`sort`, `dir`) and carry over when the tag, Source or Recently updated filter changes.
- The "Updated" badge, Stale, Failed and "checked" annotations stay item-level and are unaffected by the Source filter.
- No schema change and no change to how any price is computed; the Source price reuses the per-source result the Latest-price replay already produces.

## Capabilities

### New Capabilities
- `view-terms-filters`: the recently-updated toggle and Source filter on the `view_terms` list: option sets, defaults, composition with the tag filter, URL state, and what the Source filter changes in the Price column, delta and sparkline.

### Modified Capabilities
- `item-list-latest-price`: adds the requirement that a Source-scoped price on the list is that Source's own latest known price (the same per-source value that feeds the cross-source minimum), so the Source view and the default view cannot disagree.

## Impact

- `tracking/views.py`: `SearchableListView` reads the two parameters, filters the item list, exposes per-source prices from `_resolve_latest_known_prices_and_series`, and builds the Source option list and per-item delta. `_resolve_latest_known_prices_and_series` also returns each pair's final winner so it can be reused (its existing callers keep working).
- `tracking/templates/tracking/searchableitem_list.html`: filter controls, Source-mode price cell with delta, tag links that carry the filters.
- `tracking/tests/`: new tests extending `test_list_price_source.py` or a new `test_view_terms_filters.py`.
- Demo mode: GET-only, so nothing to allowlist. The page works unchanged there.
- No migrations, dependencies, or data backfill.
