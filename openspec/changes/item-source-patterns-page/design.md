## Context

See proposal.md for the motivation and spec deltas for the required behaviour.

Relevant current state:

- `BulkEditItemsForm` builds per-Source pattern rows and manual-add boxes from `source_pattern_groups_for_items`, but the form also carries priority, active state, tags, provider, and expected values. `_apply_bulk_edit_to_item` mixes those item-level edits with its pattern-editing loop.
- `matching.title_matches_rules` is the only rule for title patterns. It has two runtime callers: `parsers.JSONSearchParser.add_result` at scrape time and `matching.result_matches_item_source` at read time. Results that fail at scrape time are never stored.
- `tracking/demo/middleware.py` refuses unsafe requests to any URL name not on its allowlist, and `DemoProtectedObjectMixin` refuses requests aimed at seeded objects.
- Bootstrap's JS bundle is already loaded by `base.html`, but no page initialises tooltips or popovers yet.

## Goals / Non-Goals

**Goals:**

- Reuse Bulk Edit's row markup, parsing, and merge logic rather than creating a second pattern-editing path.
- Keep the stored pattern list as the single source of truth, with every pattern stored as typed.
- Keep existing sources behaving identically until an operator opts in.

**Non-Goals:**

- Previewing a pattern against live vendor listings, or re-fetching during feedback.
- Recording rejected scrape titles so feedback can count them.
- Adding per-pattern required/optional flags or a separate Required list.

## Decisions

### 1. Store a boolean, not a generated regex

Add `ItemSource.title_include_require_all = BooleanField(default=False)`. `title_matches_rules` gains a keyword argument `require_all_includes=False` and uses `all(...)` instead of `any(...)` when it is set.

Because each pattern is evaluated separately, this avoids problems a generated lookahead such as `(?=.*a)(?=.*b)` would introduce. An unwrapped alternative like `8GB|Founders` can silently produce false negatives inside a lookahead, and an inline flag like `(?i)foil` compiles alone but fails once wrapped.

Alternatives considered:

- **Generate a combined regex on the fly:** gives the same result as `all(...)` with more code and the traps above.
- **Generate once and store it separately:** needs a stored field as well, plus logic to keep two copies in sync.
- **Separate Required list:** handles older either/or rows without any merging, but needs a third list on every form and in the demo data. The operator chose the smaller option, and either/or is written on one line.

### 2. Pass the setting explicitly through existing paths

`result_matches_item_source` reads the field from the `ItemSource` it already receives. `scrape.py` sets a new `parser.include_require_all` attribute next to the existing pattern attributes, and `JSONSearchParser.__init__` gets a matching keyword defaulting to `False`. Existing `title_matches_rules` callers and tests remain valid through the keyword default.

### 3. Add a dedicated view and form, sharing pattern logic with Bulk Edit

Add `ItemPatternsView` at `item/<int:pk>/patterns/` (URL name `item_patterns`), using `DemoProtectedObjectMixin`, plus `ItemPatternsForm`.

Extract the row-building helpers (`_add_tristate_field`, `_build_source_pattern_groups`) and manual-pattern validation from `BulkEditItemsForm` into a shared mixin. Extract the pattern-editing loop from `_apply_bulk_edit_to_item` into a helper taking one `ItemSource` and its add/remove sets. Bulk Edit's behaviour must not change, and its existing tests guard that.

Alternative considered: re-enter `BulkEditItemsView` with a one-item selection and a flag. That would add branching to Done handling and field rendering in a workspace with a different contract (best-effort per item, POST-only entry, Done to `view_terms`).

### 4. Expand All sources into per-source sets on the server

All sources fields use their own name prefixes, so they cannot collide with a Source key. Before saving, the form's data is expanded into one add set and one remove set per source. The existing helper order, remove then merge, gives the spec's rule that an explicit add wins for that source.

The Require all control follows the same pattern: a three-state value that, when not leave unchanged, replaces each per-source checkbox value in that round. A plain checkbox cannot be used for the All sources control because it cannot represent leave unchanged, which is the same reason Bulk Edit's `active` control is three-state.

### 5. Save atomically and redirect after POST

A successful apply saves in one `transaction.atomic()`, adds a success message, and redirects to the page's own GET URL. This gives the spec's no-reapply behaviour, and match feedback always reads saved state. A validation failure re-renders without saving, keeping typed entries and row selections.

Bulk Edit stays best-effort because it spans many items and each deserves an independent outcome. Here, one operator is making one decision about one item, so a partial save would be misleading.

Only changed sources are saved. Applying with no changes shows a neutral message, not a success message. This needs a before/after comparison of each source's three fields, which is simple because the data is already loaded.

### 6. Compute match feedback per page load using the existing check

The view loads distinct `(source_id, title, category, product_line)` values from `SearchResult` for the item in one query, and tests each with `result_matches_item_source`. A title counts as matching if any of its value combinations passes. This reuses the detail page's check, so the two pages cannot disagree. The query is bounded to one item's stored rows and does not loop per source.

Feedback covers the whole stored history for that item and source rather than only recent updates, since the count's purpose is showing how strict the current patterns are against known titles. It does not use the Latest price replay logic.

### 7. Use row annotations and hide per-source counts

The shared tri-state partial currently prints "Active on X / Y items". It will accept an optional pre-built annotation instead, so All sources rows can show "On X / Y sources" without affecting Bulk Edit output.

Per-source rows show no count, because a stored pattern on one source is always "1 / 1". In demo mode the rows also list presets that aren't set, so those rows show "Active" only when the pattern is stored.

### 8. Use a Bootstrap popover for regex help

A shared `_regex_help.html` partial renders a small "?" button with a Bootstrap popover triggered on hover and focus, so it works for keyboard and pointer users. Its HTML is static template content, with no user input. `base.html` initialises `[data-bs-toggle="popover"]` once after the Bootstrap bundle. A popover is used because the help has several example lines.

The partial is included once per page: at the top of the patterns section on the new page and in Bulk Edit, at the top of the single-source form, and beside the source forms heading on Bulk Add. It renders nothing when `demo_mode` is true, because visitors cannot type patterns. The either/or reminder is plain text beside the Require all controls, and in `ItemSourceForm`'s `help_text` for the checkbox.

### 9. Show the setting through existing form flow

Adding the field to `ItemSourceForm.Meta.fields` makes it appear on the Add and Edit forms and on Bulk Add, whose template renders every field. `create_items_from_bulk_add` builds `ItemSource` rows by hand, so it must pass the new value explicitly. The generic form loops place labels above inputs, so a checkbox needs a small template branch on those forms for correct alignment.

The Sources table adds a column showing "All" or "Any". The admin gains the field so it remains complete.

## Risks / Trade-offs

- [Enabling Require all on a source with older either/or rows requires both, which can drop everything] → Reminder text sits beside the control, and match feedback shows the drop immediately. Patterns aren't rewritten automatically because they must stay as typed.
- [Results dropped at scrape time can't be recovered, and feedback only sees stored titles] → The warning lets an operator fix a pattern before the next scrape. Feedback wording says "stored titles", so it doesn't imply coverage of current vendor listings.
- [A term that one vendor leaves out of its titles, such as `wt` listing `(HOB)` with no card number, empties that source] → All sources applies to every source by design. Feedback flags the source at 0 matches, and its own remove row reverses the change for that source only.
- [A source already narrowed by earlier patterns has fewer stored titles, so a high match ratio can look better than it is] → Accepted. Wording stays literal and the limit is documented here.
- [Refactoring Bulk Edit helpers could change its behaviour] → Refactor first, with the existing test suite passing unchanged before adding new behaviour.
- [Demo field-count limits could reject a larger form] → Preset rows repeat in each group, so add a demo test submitting the page for an item with several sources.
- [A popover won't show if Bootstrap's CDN script fails to load] → The rest of the page keeps working; existing dropdown navigation has the same dependency.

## Migration Plan

Add a single migration for the new field with `default=False`. No data migration is needed, and existing results are unaffected until an operator enables the setting.

Deploy with the normal migrate step. To roll back, deploy the previous code and reverse the migration, which removes the field. Any source that had Require all enabled returns to matching any Include pattern, and stored patterns are unaffected. Results rejected while the setting was on stay unavailable, as with any scrape-time rejection.
