## Why

Changing include/exclude patterns on one item's sources takes a long loop: open the item's Sources page, edit one source, save, land on the main view, find the item again, and repeat for the next source. This gets in the way of a common need: narrowing a search across every source with a term such as a card number, GPU model, or VRAM size.

The existing Include list can't express that need well. A title is kept if it matches any Include pattern, so adding `5070` and `16\s?GB` keeps a "GeForce RTX 4060 16GB", and adding a term to a source that already has Include patterns can widen it rather than narrow it.

## What Changes

- **Patterns page for one item:** add a page, linked from the item's Sources page, that edits Include and Exclude patterns for all of that item's sources in one place, using the same add/remove/unchanged controls and free-text boxes as Bulk Edit. It stays open between Apply rounds, and Done returns to the Sources page.
- **All sources group:** when an item has two or more sources, add one box that adds patterns to every source, plus rows that remove or add an existing pattern across every source.
- **Require all setting:** add a per-source setting that means a title must match every Include pattern rather than at least one. It is off by default, so existing sources behave as they do today. Patterns stay stored as typed, and no combined regex is generated.
- **Setting controls:** offer the setting as a checkbox per source on the patterns page, as a leave/require all/match any control in the All sources group, and on the single-source form used by Add, Edit, and Bulk Add. The Sources page table shows the current setting.
- **Match feedback:** show each source's count of stored titles that currently match, such as "12 of 15 stored titles match", with a warning at 0. Patterns are applied at scrape time and rejected results are not stored, so a too-strict pattern otherwise fails silently and permanently.
- **Regex help:** add a short help tooltip wherever patterns can be typed, covering general techniques such as `\s?` for an optional space and `\b137\b` for a whole number. Add a reminder beside the Require all control that either/or belongs on one line, such as `Foil|Etched`.
- **Redirect fix:** saving a single-source edit now returns to that item's Sources page instead of the main item list, matching what Add and Delete already do.
- **Demo mode:** allow the new page on visitor-created items. Patterns stay limited to the presets, with no free-text boxes, while the Require all controls remain because they involve no typed regex.

Out of scope: editing URL suffix or pinned URL on the new page (these are usually unique per source), and adding the All sources group or Require all control to the multi-item Bulk Edit workspace.

## Capabilities

### New Capabilities
- `item-source-pattern-editing`: the single-item patterns page, All sources group, Require all setting, match feedback, regex help, and the return path after a single-source edit.

### Modified Capabilities
- `retroactive-result-matching`: re-validation of stored results also honours a source's Require all setting.
- `demo-mode`: the write allowlist gains the patterns page, and the preset-only rule explicitly covers it.

## Impact

- **Data model:** one new `ItemSource` boolean field and a migration. Existing rows default to off, so their results don't change.
- **Matching:** `tracking/matching.py`, `tracking/parsers.py`, and `tracking/scrape.py` read the setting, so it applies at scrape time and at read time.
- **Forms and views:** `tracking/forms.py` shares pattern row and apply logic between Bulk Edit and the new page, and `ItemSourceForm` gains the checkbox. `create_items_from_bulk_add` must save the new field. `tracking/views.py` and `tracking/urls.py` gain the new view and route, and `ItemSourceUpdateView` changes its redirect.
- **Templates:** a new patterns page, a shared regex help partial, a global tooltip initialisation in `base.html`, and updates to the Sources page, single-source form, Bulk Add, and Bulk Edit.
- **Demo:** `tracking/demo/middleware.py` adds the new route to its allowlist.
- **Dependencies:** none added.
