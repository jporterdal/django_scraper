## Context

`SearchableListView` (`tracking/views.py`) renders `view_terms` as one unpaginated table. DataTables is used only for column sorting (`paging: false`, `searching: false`), so "the current page" is the whole list after the existing `?tag=` filter.

Three facts shape the approach:

- The "Updated" badge is not stored. `_annotate_item_list_status` derives `list_status` in Python from each item's latest-run `FetchJob`s (`stored_count > 0` on an all-success run). A recent-update filter therefore cannot be a queryset `.filter()`; it has to run on the annotated list.
- The per-item Latest price is computed in Python by `_resolve_latest_known_prices_and_series`, which already replays every `(item, source)` pair via `_replay_source_series` and takes the cheapest `final_winner` across sources. The per-source price this change needs is the value the function already computes and then discards, except for its series.
- The whole page is wrapped in `<form method="post" action="update">` for the Update buttons, so filter controls cannot be a nested `<form>`. The existing tag filter already solves this with plain links, and those links currently drop any other query parameter.

See `proposal.md` for the motivation and `specs/view-terms-filters/spec.md` for the behaviour.

## Goals / Non-Goals

**Goals:**
- Filter and Source view entirely in GET parameters (`recent=1`, `source=<Source.key>`), composing with `tag`.
- No second price implementation: the Source price and the default price come from the same replay, so they cannot drift (spec `item-list-latest-price`).
- Do the expensive replay only for items that survive the cheap filters.

**Non-Goals:**
- No pagination, server-side search, new sortable columns or server-side sorting. DataTables still does the sorting; only its state is carried (D9).
- No persisted preference (no session or per-user default). The URL is the state.
- No change to what "Updated" means or to how any price is calculated.
- No scoping of "Update All Active" or "Update Selected" to the filters. Hidden rows are simply not checkable.
- No multi-Source selection.

## Decisions

**D1. Filter in Python inside `get_context_data`, in a cheap-to-expensive order.**
The order is: annotate status, build the Source options, apply the Recently updated filter, apply the Source filter, then run the price replay on the survivors. Status annotation needs only `FetchJob` queries and the `last_checked_at` annotation, and Source membership needs one `ItemSource` query, so the replay (the heaviest step, reading all `SearchResult` rows) never touches hidden items.
*Alternative: filter in the queryset.* Rejected for recency, since `list_status` has no SQL form; it would mean re-implementing the rollup in SQL and maintaining two copies. Source membership could be a queryset `.filter(itemsource__source=...)`, but then the options would have to be computed separately anyway, so one `ItemSource` query serves both and keeps the filtering in one place.

**D2. Source options come from the tag-filtered list, before the other two filters.**
One query, `ItemSource` for the listed item ids, gives both the option set and the membership map `{item_id: {source_key}}`. Computing options before narrowing keeps the choice list stable while the operator toggles Recently updated or switches Source (otherwise picking `a` would collapse the list to just `a`, and choosing another Source would need two clicks). Inactive items are on the page today, so their sources count.
Options are ordered by Source name, labelled with `name` (falling back to `key`), and identified by `key`, which is the primary key and already the user-facing identifier.

**D3. Expose each pair's final winner from the replay by splitting the function, not changing its return shape.**
`_resolve_latest_known_prices_and_series(items)` returns `(latest_prices, series_by_pair)` and is used by `_resolve_latest_known_prices` (imported by `test_scrape.py`). Add an inner helper that returns `(series_by_pair, winner_by_pair)` and rebuild the existing function on top of it, leaving both existing signatures untouched. The list view calls the inner helper and gets `winner_by_pair[(item_id, source_key)] = (price, title)` for free.
*Alternative: a three-tuple return.* Rejected because it breaks every caller for no gain.

**D4. The Source view reuses the item's cross-source minimum for the delta.**
Delta = `source_price - latest_prices[item].price`. Because both come from the same replay, the delta is never negative and the "Lowest" case is `delta == 0`, which also covers a tie with another Source (spec: "Another source ties the lowest"). Compare using the stored values (floats from `SearchResult.price`) after rounding both to cents, so a representation difference cannot produce "+$0.00".
The view sets plain attributes on each item (`source_price`, `source_title`, `source_delta`, `source_is_lowest`), alongside the existing `latest_known_minprice*` attributes, so the template stays declarative. In All mode the new attributes are unset and the cell renders as today.

**D5. Sparkline follows the selected Source via the existing `series_by_pair`.**
`forjson` currently picks `series_by_pair[(item, winning_source)]`. In Source mode it picks `(item, selected_source)` instead. No new data is needed. An item with no price from the Source gets an empty history and so no chart, as today for unpriced items.

**D6. The two filters and the tag compose through `{% querystring %}`.**
The project is on Django 6, which has `{% querystring %}`. Tag links become `{% querystring tag=tag.pk update=None %}`, the tag "All" link `{% querystring tag=None update=None %}`, and the new controls set or clear only their own key. This preserves the other filters automatically, and also drops the transient `update=<id>` progress parameter so a filter click does not re-trigger the progress partial.
The new controls are links styled as the existing tag buttons: a toggle button for Recently updated, and a button group for Source with "All" first. They sit in a filter row that is always rendered, not inside the `{% if tags %}` block, since the filters are useful when no tags exist.
*Alternative: a `<select>` for Source.* Rejected: it would need JavaScript to navigate or a nested form (invalid inside the update form). A button group matches the tag row, and the number of vendors is small.

**D7. Parameter handling is lenient.**
`recent` is on only for the value `1`. A `source` value not in the option set is treated as All, with no error or redirect (spec "Unknown Source falls back to All"). The template receives the resolved selection, not the raw parameter.

**D8. Empty states.**
`searchableitem_list.html` shows "No search terms yet" when `object_list` is empty. With an active filter and an otherwise non-empty page, it shows a "No items match the current filters" row with a clear-filters link instead, so an empty result is not mistaken for an empty database. The view tells the template whether any filter is active and the total before filtering is nonzero.

**D9. The sort lives in the URL and is applied in the browser.**
`sort` is one of `term`, `tags`, `priority`, `price`; `dir` is `asc` or `desc`. A missing or unknown `sort` leaves the server's order, and a missing or unknown `dir` means `asc`. The template script passes the pair to DataTables as its initial order. When the operator sorts by a header, the script writes the pair into the address with `history.replaceState` and into every filter link (toggle, Source buttons, tag links, clear filters), without reloading. Server-rendered links already keep the two parameters, because `{% querystring %}` preserves keys it is not told to change. `price` means the displayed price, so under a Source it sorts by that Source's price. The view does not read either parameter.
*Alternative: keep the sort in `sessionStorage`.* Rejected: it would re-apply an old sort on a later visit, and the URL is already the state.

## Risks / Trade-offs

- [Reordering the work in `get_context_data` changes when `_annotate_item_list_status` runs] → It only sets attributes on the item objects and reads nothing set by the price step, so moving it earlier is safe. The existing list tests cover it, and a new test asserts the badge is unchanged under a Source filter.
- [Recently updated is item-level, so under a Source filter an item can show "Updated" because a different Source stored a price] → Specified deliberately (spec "Badge stays item-level"): the badge describes the item's run, and re-deriving a per-Source status would be a second definition of "Updated" to maintain. Revisit if it confuses in practice.
- [Float comparison for the delta] → Round both operands to cents before comparing and subtracting (D4).
- [Many Sources would make the button group wide] → It wraps like the tag row. Acceptable for the current handful of vendors; a `<select>` is the fallback if the list grows.
- [Demo mode] → The change is GET-only and reads the same data, so there is nothing to allowlist. A test with `override_settings(DEMO_MODE=True)` confirms the filters work there.

## Migration Plan

No schema change and no data backfill. Deploy as a normal release; roll back by reverting the commit. Existing bookmarks without parameters keep working and show the All view.
