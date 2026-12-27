## 1. Tests first

- [x] 1.1 Add `tracking/tests/test_view_terms_filters.py` (extend `test_list_price_source.py` helpers/factories) with failing tests for the recently-updated toggle: default off shows all statuses; `?recent=1` shows only Updated items; the empty-result message appears with a clear link; state survives a reload (the control renders as on). Verify: `python manage.py test tracking.tests.test_view_terms_filters --settings=django_scraper.settings_test` fails on these tests for the expected reason (no filter behaviour yet).
- [x] 1.2 In the same module, add failing tests for the Source filter: All present and default; options are the union of listed items' sources and exclude unlinked sources; options follow the tag filter and do not shrink under `recent=1` or a selected Source; unknown `source` falls back to All; only items with the Source are listed; a Source with no price still lists the item with a dash and no delta. Verify: tests fail for the expected reason.
- [x] 1.3 Add failing tests for Source pricing: Source price and title replace the lowest overall price; delta `+$X.XX` when above; "Lowest" when equal or tied; no delta in All view; out-of-stock and excluded-row cases from `specs/item-list-latest-price/spec.md`; sparkline JSON carries the selected Source's series; the Updated badge stays item-level under a Source; "Update All Active" is not scoped by filters; tag links keep `recent` and `source`; filters work under `override_settings(DEMO_MODE=True)`. Verify: tests fail for the expected reason.

## 2. View logic

- [x] 2.1 In `tracking/views.py`, split `_resolve_latest_known_prices_and_series` into an inner helper returning `(series_by_pair, winner_by_pair)` and rebuild the existing function and `_resolve_latest_known_prices` on it, keeping both signatures. Verify: existing `test_scrape` and `test_list_price_source` tests still pass.
- [x] 2.2 In `SearchableListView.get_context_data`, reorder to: annotate status, build the Source option set and membership map from one `ItemSource` query, apply the Recently updated filter, apply the Source filter (unknown Source treated as All), then run the replay on the surviving items only. Expose the resolved selection, the options (ordered by name, labelled name-or-key), and an "any filter active" flag. Verify: the 1.1 and 1.2 tests pass.
- [x] 2.3 In Source mode, set `source_price`, `source_title`, `source_delta` and `source_is_lowest` on each item (cents-rounded comparison against the item's cross-source minimum) and build the sparkline JSON from the selected Source's series. Verify: the 1.3 pricing and sparkline tests pass.

## 3. Template

- [x] 3.1 In `searchableitem_list.html`, add an always-rendered filter row with the Recently updated toggle and the Source button group (All first) using `{% querystring %}` links that set only their own key and clear `update`. Verify: tests for control state and links pass, and rendering the page with no tags still shows the row.
- [x] 3.2 Change the tag "All" link and per-tag links to `{% querystring %}` so they keep `recent` and `source`. Verify: the tag-link test from 1.3 passes.
- [x] 3.3 Render the Source-mode price cell (price, title, delta or Lowest marker, dash when unpriced), keep `data-order` following the displayed price, and add the filtered empty-state row with a clear link. Verify: the pricing and empty-state tests pass.

## 4. Final check

- [x] 4.1 Run the full suite with `python manage.py test tracking --settings=django_scraper.settings_test`. Verify: all tests pass.
- [x] 4.2 With `runserver`, open `view_terms` on dev data and try the toggle, a Source, and a tag together; also with `DEMO_MODE=True`. Verify: lists, prices, deltas and sparklines look right in both modes, and the browser console shows no errors.
- [x] 4.3 Run `openspec validate view-terms-recent-and-source-filters --strict`. Verify: it reports the change as valid.

## 5. Sort carry-over

- [x] 5.1 Add tests that the toggle, Source, tag and clear-filters links keep `sort` and `dir`, and that an unrecognised value renders normally. Verify: they pass (server-rendered links already preserve unknown keys).
- [x] 5.2 In `searchableitem_list.html`, apply `sort`/`dir` as the DataTables initial order, and on sorting update the address and filter links (D9). Verify: a headless-browser run shows the sort carrying over between All, a Source, a tag and Recently updated, and surviving a reload.
- [x] 5.3 Run the full suite and `openspec validate view-terms-recent-and-source-filters --strict`. Verify: both pass.
