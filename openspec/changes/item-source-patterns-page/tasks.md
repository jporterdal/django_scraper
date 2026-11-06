## 1. Require all setting and matching

- [ ] 1.1 Add `ItemSource.title_include_require_all` (default off) and its migration, and add it to the `ItemSource` admin; verify `manage.py makemigrations --check` reports no further changes and existing rows read as off
- [ ] 1.2 Add `require_all_includes` to `title_matches_rules`; verify with `test_matching.py` cases for off, on, an either/or line, older separate rows, an empty Include list, and Excludes staying unaffected
- [ ] 1.3 Pass the setting through `result_matches_item_source`; verify with a retroactive matching test where enabling and then disabling Require all removes and restores a stored row's eligibility
- [ ] 1.4 Pass the setting through `JSONSearchParser` and `scrape.py`; verify with a parser test that a title matching only one pattern isn't stored when the setting is on, and that the default stays match-any

## 2. Refactor shared Bulk Edit logic

- [ ] 2.1 Extract `_add_tristate_field`, `_build_source_pattern_groups`, and manual-pattern validation into a shared form mixin; verify `test_bulk_item_editing.py` passes without test changes
- [ ] 2.2 Extract the per-`ItemSource` pattern loop from `_apply_bulk_edit_to_item` into a shared helper; verify `test_bulk_item_editing.py` passes without test changes
- [ ] 2.3 Let `_bulk_edit_tristate_row.html` accept an optional pre-built annotation; verify Bulk Edit still renders "Active on X / Y items" in its existing tests

## 3. Patterns form and apply logic

- [ ] 3.1 Create `ItemPatternsForm` with per-source rows, free-text boxes, and Require all checkboxes reflecting stored values; verify with form tests that only linked sources appear and that no item-level, URL suffix, or pinned URL fields exist
- [ ] 3.2 Add the All sources fields, shown only with two or more linked sources, with union rows and "On X / Y sources" annotations; verify with tests for a one-source item, a two-source item, and the count wording
- [ ] 3.3 Implement expansion of All sources into per-source add and remove sets; verify with tests for adding to every source, removing from every source, an explicit per-source add winning over an All sources remove, and no `ItemSource` being created
- [ ] 3.4 Implement the three-state Require all control overriding per-source checkboxes; verify with tests for leave unchanged, require all, and match any
- [ ] 3.5 Implement atomic apply with regex validation across all boxes; verify with tests that one invalid line changes nothing, reports its error beside the box, and keeps other entries, and that a simulated save failure rolls back every source
- [ ] 3.6 Keep patterns exactly as typed and make adds and removes idempotent; verify with tests that stored lists keep their separate entries, have no duplicates, and leave unrelated patterns unchanged

## 4. Patterns page

- [ ] 4.1 Add `ItemPatternsView` and the `item_patterns` route with redirect-after-POST, a neutral message for a no-change submission, and Done returning to Sources; verify with view tests including a repeated GET not changing data
- [ ] 4.2 Compute match feedback per source from distinct stored rows using `result_matches_item_source`; verify with tests for a partial count, the 0-match warning, no stored results, a title failing only the search term, and a query-count check that stays constant as sources are added
- [ ] 4.3 Create the page template with the All sources group, per-source groups, Require all controls and either/or reminder, feedback, Apply, and Done; verify render tests cover each element, and view the page in the running app at desktop and phone widths in both themes
- [ ] 4.4 Add the Edit Patterns link and a Require all column to `item_source_list.html`; verify with tests that the link is hidden with no sources and for protected demo items, and that the column shows "All" or "Any"

## 5. Single-source forms and redirect

- [ ] 5.1 Change `ItemSourceUpdateView` to redirect to the item's Sources page; verify with an `assertRedirects` test in `test_item_source.py` and an invalid submission test staying on the form
- [ ] 5.2 Add the setting and reminder text to `ItemSourceForm` with correct checkbox layout in `item_source_form.html` and `bulk_add_form.html`; verify with tests that Add and Edit save it, and view both forms in the running app
- [ ] 5.3 Save the setting in `create_items_from_bulk_add`, including through the dynamically added source form; verify with a `test_bulk_add.py` test that created sources have it on when ticked and off otherwise

## 6. Regex help

- [ ] 6.1 Add `_regex_help.html` with the required examples and add one popover initialisation to `base.html`; verify in the running app that the popover opens on hover and on keyboard focus, and that other pages show no console errors
- [ ] 6.2 Include the partial on the patterns page, single-source form, Bulk Add, and Bulk Edit; verify with render tests that each page includes it

## 7. Demo mode

- [ ] 7.1 Add `item_patterns` to `DEMO_ALLOWED_WRITE_URL_NAMES`; verify with demo tests that a visitor-created item can be changed and that a seeded item is refused for both GET and POST
- [ ] 7.2 Offer preset rows with an "Active" label when stored, and no free-text boxes or regex help, including in the All sources group; verify with demo tests for rendering, for a rejected non-preset submission saving nothing, and for a Require all change saving
- [ ] 7.3 Verify the page stays within demo request limits with a demo test submitting a visitor-created item linked to every preset Source

## 8. Documentation and final checks

- [ ] 8.1 Update `README.md` to describe the patterns page, Require all, and match feedback; verify the README's commands and page names match the implementation
- [ ] 8.2 Run `python manage.py test tracking --settings=django_scraper.settings_test` and `openspec validate item-source-patterns-page --strict`; verify both pass
- [ ] 8.3 Walk through the original use case in the running app on an item with several sources: add a model number and a VRAM term to all sources, enable Require all, and confirm feedback and stored rows behave as specified; confirm the walkthrough finishes without going back to the main item list
