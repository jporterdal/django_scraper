# item-source-pattern-editing

## Purpose

Lets an operator manage the title patterns on all of one item's sources from a single page, require every Include pattern to match, and see how pattern changes affect stored results before the next scrape discards anything.

## Requirements

### Requirement: An item's Sources page links to its patterns page
An item's Sources page SHALL offer a link to that item's patterns page whenever the item has at least one linked source. The page SHALL be scoped to exactly that item and SHALL NOT require selecting the item from the main item list.

#### Scenario: Item with sources shows the link
- **WHEN** an operator views the Sources page of an item with at least one linked source
- **THEN** the page offers a link to that item's patterns page

#### Scenario: Item without sources shows no link
- **WHEN** an operator views the Sources page of an item with no linked sources
- **THEN** no patterns page link is shown, and the existing prompt to add a source remains

### Requirement: Saving a single-source edit returns to the item's Sources page
Saving the single-source edit form SHALL return the operator to the Sources page of the item that source belongs to, not to the main item list.

#### Scenario: Save returns to the same item
- **WHEN** an operator edits a source on an item and saves valid changes
- **THEN** the changes are saved and the operator lands on that item's Sources page with a confirmation message

#### Scenario: Invalid edit stays on the form
- **WHEN** an operator submits the single-source edit form with an invalid regular expression
- **THEN** nothing is saved and the form is shown again with the error

### Requirement: The patterns page edits each source's patterns from one page
The patterns page SHALL show one group per source linked to the item, labelled with the source's name. Each group SHALL offer separate Include and Exclude sections containing one row per stored pattern, with add, remove, and leave-unchanged states defaulting to leave unchanged, plus a free-text box accepting one new pattern per line. A section with no stored patterns SHALL state that no patterns are defined. The page SHALL only edit patterns and the Require all setting; it SHALL NOT offer URL suffix, pinned URL, or item-level fields such as priority, tags, or expected values.

Patterns SHALL be stored exactly as typed, each as its own entry. Adding a pattern a source already has, or removing one it does not have, SHALL have no effect. Changing one pattern SHALL NOT alter any other pattern on that source.

#### Scenario: Different patterns for each source in one submission
- **WHEN** an operator types one new Include pattern in the first source's box and a different Exclude pattern in the second source's box, then applies
- **THEN** each source gains only the pattern entered for it, stored as typed

#### Scenario: Removing one pattern keeps the others
- **WHEN** a source has Include patterns `5070` and `16\s?GB`, and the operator sets the `16\s?GB` row to remove and applies
- **THEN** the source's Include list contains only `5070`

#### Scenario: Sources not linked to the item are not offered
- **WHEN** a source exists in the system but is not linked to the item
- **THEN** the page shows no group for it, and applying changes does not link it

#### Scenario: Item-level fields are not offered
- **WHEN** an operator opens the patterns page
- **THEN** no controls for URL suffix, pinned URL, priority, active state, tags, metadata provider, or expected values are shown

### Requirement: The patterns page stays open across edit rounds
Applying changes SHALL save them and return the operator to the same item's patterns page with every control reset to its default, so further rounds can follow. A Done action SHALL return the operator to the item's Sources page. Reloading the page after a successful apply SHALL NOT apply the changes again.

#### Scenario: Apply keeps the operator on the page
- **WHEN** an operator applies a change
- **THEN** the patterns page is shown again with the stored patterns updated and a confirmation message

#### Scenario: Reload does not reapply
- **WHEN** an operator reloads the page immediately after applying a change
- **THEN** no pattern or setting changes again

#### Scenario: Done returns to the Sources page
- **WHEN** an operator chooses Done
- **THEN** they land on that item's Sources page

### Requirement: Applying changes to an item is all-or-nothing
All changes submitted in one round SHALL be validated before any are saved. Every free-text line SHALL be validated as a regular expression. If any line is invalid, or the save fails, no pattern or setting on any of the item's sources SHALL change. After a validation error, the page SHALL report the error beside the affected box and SHALL keep the operator's other entries.

#### Scenario: One invalid pattern blocks the whole round
- **WHEN** an operator enters a valid pattern for one source and an invalid regular expression for another, then applies
- **THEN** neither source changes, the invalid pattern is reported, and both typed entries remain on the page

### Requirement: The All sources group applies a change to every linked source
When an item has two or more linked sources, the patterns page SHALL show an All sources group above the per-source groups. An item with fewer than two linked sources SHALL NOT show this group.

The group SHALL offer Include and Exclude free-text boxes whose lines are added to every linked source. It SHALL also offer one row per distinct pattern stored on any linked source, separately for Include and Exclude, with add, remove, and leave-unchanged states defaulting to leave unchanged. Each row SHALL show how many of the item's sources have that pattern, worded "On X / Y sources". Add SHALL add the pattern to every linked source lacking it; remove SHALL remove it from every linked source having it.

If a row or box in the group conflicts with a row in a source's own group for the same pattern, an explicit add SHALL take precedence for that source, so the pattern ends up present.

#### Scenario: Adding one pattern to every source
- **WHEN** an item has three linked sources and the operator types `\b137\b` into the All sources Include box and applies
- **THEN** all three sources have `\b137\b` in their Include lists

#### Scenario: Source count is shown on a row
- **WHEN** an Exclude pattern is stored on two of an item's three sources
- **THEN** the All sources group shows that pattern with "On 2 / 3 sources"

#### Scenario: Removing a pattern from every source
- **WHEN** an Exclude pattern is stored on two of three sources and the operator sets its All sources row to remove and applies
- **THEN** no source has that Exclude pattern, and the sources' other patterns are unchanged

#### Scenario: A single-source item has no All sources group
- **WHEN** an item has exactly one linked source
- **THEN** the patterns page shows no All sources group

#### Scenario: A per-source add overrides an All sources remove
- **WHEN** a pattern's All sources row is set to remove, the same pattern's row in one source's group is set to add, and the operator applies
- **THEN** that source keeps the pattern and every other linked source loses it

### Requirement: A source can require every Include pattern to match
Each item-source SHALL have a Require all setting, off by default. With the setting off, a title SHALL pass the Include check if it matches at least one Include pattern. With the setting on, a title SHALL pass only if it matches every Include pattern. An empty Include list SHALL pass in both cases. The setting SHALL NOT change Exclude behaviour: a title matching any Exclude pattern SHALL be rejected.

The setting SHALL apply both when scraped results are accepted for storage and when stored results are re-validated. Each stored pattern SHALL be evaluated separately and unchanged; enabling the setting SHALL NOT rewrite, merge, or replace stored patterns.

#### Scenario: Off keeps today's behaviour
- **WHEN** a source has Include patterns `5070` and `16\s?GB` with Require all off, and a result is titled "GeForce RTX 4060 16GB"
- **THEN** the title passes the Include check

#### Scenario: On requires every pattern
- **WHEN** the same source has Require all on
- **THEN** "GeForce RTX 4060 16GB" fails the Include check and "GeForce RTX 5070 16 GB" passes it

#### Scenario: Either/or on one line still works when required
- **WHEN** a source has Require all on with Include patterns `5070` and `8GB|Founders`, and a result is titled "GeForce RTX 5070 Founders"
- **THEN** the title passes the Include check

#### Scenario: Separate rows are all required
- **WHEN** a source has Require all on with Include patterns `Foil`, `Etched`, and `\b137\b`, and a result is titled "Lightning Bolt [137] [Etched]"
- **THEN** the title fails the Include check, because it does not match `Foil`

#### Scenario: Scrape-time rejection honours the setting
- **WHEN** a scrape returns a title that matches only one of a source's patterns and the source has Require all on
- **THEN** that result is not stored

#### Scenario: Enabling the setting leaves patterns unchanged
- **WHEN** an operator enables Require all on a source with two Include patterns
- **THEN** the source still stores those same two patterns as separate entries

#### Scenario: Excludes are unaffected
- **WHEN** a source has Require all on and a title matches every Include pattern and any Exclude pattern
- **THEN** the title is rejected

### Requirement: The Require all setting can be set and seen wherever it matters
The patterns page SHALL show a Require all checkbox for each source, reflecting its stored value. The All sources group SHALL offer a three-state control (leave unchanged, require all, match any) defaulting to leave unchanged. When that control is not set to leave unchanged, it SHALL override the per-source checkboxes in that round. The single-source add and edit forms and the Bulk Add source form SHALL also offer the setting, and it SHALL be saved on every source they create or edit. An item's Sources page SHALL show each source's current setting.

The multi-item Bulk Edit workspace SHALL NOT change the setting. A pattern it adds to a source with Require all on is subject to that setting.

#### Scenario: Checkbox reflects the stored value
- **WHEN** an operator opens the patterns page for an item with one source set to Require all and another not
- **THEN** only the first source's checkbox is ticked

#### Scenario: Leave unchanged respects each checkbox
- **WHEN** the All sources control stays at leave unchanged and the operator ticks one source's checkbox and applies
- **THEN** only that source's setting changes

#### Scenario: All sources control overrides the checkboxes
- **WHEN** the All sources control is set to require all and one source's checkbox is unticked, and the operator applies
- **THEN** every linked source has Require all on

#### Scenario: Bulk Add saves the setting
- **WHEN** an operator creates items through Bulk Add with a source form that has Require all ticked
- **THEN** each created item's source has Require all on

#### Scenario: Bulk Edit leaves the setting alone
- **WHEN** an operator adds an Include pattern through the multi-item Bulk Edit workspace to a source with Require all on
- **THEN** the setting stays on and the new pattern must also match

### Requirement: Either/or guidance accompanies the Require all control
Wherever the Require all setting can be changed on the patterns page or single-source forms, the page SHALL explain that the setting makes every Include pattern required, and that either/or alternatives belong on one line, with an example such as `Foil|Etched`. This guidance SHALL be visible without opening a tooltip.

#### Scenario: Guidance is visible beside the control
- **WHEN** an operator views the Require all control on the patterns page
- **THEN** text beside it explains that every pattern becomes required and shows how to write an either/or on one line

### Requirement: Regex help is available wherever patterns can be typed
Every page offering free-text pattern entry SHALL offer short regular-expression help as a tooltip: the patterns page, the single-source add and edit forms, the Bulk Add page, and the multi-item Bulk Edit workspace. The help SHALL state that patterns are case-insensitive and match anywhere in the title, and SHALL include brief examples of at least: an optional space (`16\s?GB`), a whole number (`\b137\b`), alternatives (`Foil|Etched`), anything in between (`MSI.*5070`), and a literal bracket (`\(NM\)`). The tooltip SHALL be reachable by keyboard as well as pointer.

#### Scenario: Help is available on the patterns page
- **WHEN** an operator hovers over or focuses the regex help control on the patterns page
- **THEN** the short help with its examples is shown

#### Scenario: Help is available on existing pattern forms
- **WHEN** an operator opens the single-source form, Bulk Add, or the multi-item Bulk Edit workspace
- **THEN** the same regex help control is available

### Requirement: Each source shows how its stored titles match current criteria
The patterns page SHALL show, for each linked source, how many distinct titles stored for that item and source currently pass all relevance criteria, worded like "12 of 15 stored titles match". A title SHALL count as matching if any stored result with that title currently passes the same check used for retroactive matching, which covers the search term, expected values, and title patterns. The counts SHALL reflect saved state and be present whenever the page is shown.

When none of a source's stored titles match, the page SHALL show a warning that the source may contribute no price. When a source has no stored results, the page SHALL say so rather than show a count. The count SHALL NOT claim to describe titles rejected at scrape time or titles the vendor currently lists.

#### Scenario: Partial match is reported
- **WHEN** a source has 15 distinct stored titles for the item and 12 currently pass all relevance criteria
- **THEN** that source's group shows "12 of 15 stored titles match"

#### Scenario: Feedback updates after applying
- **WHEN** an operator adds an Include pattern that only 3 of 15 stored titles match, and applies
- **THEN** the page returns showing "3 of 15 stored titles match" for that source

#### Scenario: No match produces a warning
- **WHEN** an operator's change leaves none of a source's stored titles matching
- **THEN** that source's group shows a warning alongside "0 of 15 stored titles match"

#### Scenario: No stored results are stated plainly
- **WHEN** a source has no stored results for the item
- **THEN** the group states that there are no stored results yet, with no warning

#### Scenario: Unsaved changes do not affect the count
- **WHEN** a submission fails validation and the page is shown again with the operator's entries
- **THEN** the counts reflect the saved patterns, not the rejected entries

#### Scenario: Other relevance criteria are counted
- **WHEN** a stored title passes the title patterns but no longer contains the item's search term
- **THEN** that title is not counted as matching
