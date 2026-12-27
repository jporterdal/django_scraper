# view-terms-filters

## Purpose

Lets an operator narrow the `view_terms` item list to items updated in their latest run, and view the list from the point of view of a single Source, showing that Source's price and how far it sits above the cheapest option.

## Requirements

### Requirement: The list can be limited to recently updated items
The `view_terms` page SHALL offer a Recently updated toggle, off by default. While it is on, the list SHALL show only items whose list status is "Updated", the status shown by the green badge under Latest Price. While it is off, the list SHALL NOT be limited by update status. The toggle's state SHALL be carried in the page URL, so a reload or a shared link shows the same list.

#### Scenario: Toggle is off by default
- **WHEN** an operator opens the `view_terms` page without any filter parameters
- **THEN** the Recently updated toggle is off and items of every list status are shown

#### Scenario: Toggle limits the list to Updated items
- **WHEN** the toggle is on and the list contains items whose status is Updated, Unchanged, Failed, No matches and Never checked
- **THEN** only the Updated items are shown

#### Scenario: Toggle state survives a reload
- **WHEN** an operator turns the toggle on and reloads the page
- **THEN** the toggle is still on and the same items are shown

#### Scenario: No item qualifies
- **WHEN** the toggle is on and no listed item has the Updated status
- **THEN** the list shows a message that no items match the current filters, with a way to clear them, rather than the "No search terms yet" prompt

### Requirement: The list can be filtered to a single Source
The `view_terms` page SHALL offer a Source filter with an "All" choice plus one choice for each Source linked to at least one item on the page. "All" SHALL be the default and SHALL always be present, including when no item has a source. A Source choice SHALL be labelled with the Source's name. The Source filter's state SHALL be carried in the page URL. A Source that is not among the offered choices, including an unknown one, SHALL be treated as "All" without an error.

The offered Sources are those linked to items remaining after the tag filter is applied and before the Recently updated toggle or the Source filter itself narrows the list, so the choices stay stable while those two are changed.

#### Scenario: All is the default and always present
- **WHEN** an operator opens the `view_terms` page without filter parameters
- **THEN** the Source filter shows All as selected, and every listed item is shown with its usual lowest overall price

#### Scenario: Choices are the union of the listed items' sources
- **WHEN** item A is linked to sources `a` and `b`, item B to sources `b` and `c`, and source `d` exists but is linked to no listed item
- **THEN** the Source filter offers All, `a`, `b` and `c`, and does not offer `d`

#### Scenario: Choices follow the tag filter
- **WHEN** the tag filter limits the list to items linked only to source `a`
- **THEN** the Source filter offers All and `a` only

#### Scenario: Choices do not shrink when narrowing
- **WHEN** an operator selects source `a`, or turns on Recently updated
- **THEN** the Source filter still offers every Source that was offered before the change

#### Scenario: Unknown Source falls back to All
- **WHEN** the page is requested with a Source that is not offered
- **THEN** the page shows the All view with no error

### Requirement: Choosing a Source shows only items that have it and that Source's price
While a Source is selected, the list SHALL contain only items that have that Source configured, whether or not that Source currently has a price for them. The Latest Price column SHALL show that Source's own latest known price and the matching title, in place of the lowest overall price, and the price column's sort value SHALL follow the Source's price. An item whose selected Source has no current price (never fetched, out of stock, or every result excluded by relevance criteria) SHALL still be shown, with a dash in place of a price and no delta.

#### Scenario: Only items with the Source are shown
- **WHEN** source `a` is selected and item A is linked to `a` and `b` while item B is linked only to `b`
- **THEN** item A is shown and item B is not

#### Scenario: The Source's price replaces the overall lowest
- **WHEN** source `a` is selected for an item whose `a` price is $12.00 and whose lowest overall price is $9.50 from source `b`
- **THEN** the item's Latest Price shows $12.00 and the title behind it, not $9.50

#### Scenario: A configured Source with no price is still listed
- **WHEN** source `a` is selected and an item is linked to `a` but `a` has no in-stock matching result for it
- **THEN** the item is shown with a dash for its price and no delta

#### Scenario: A configured Source with no price does not hide the item's other data
- **WHEN** source `a` is selected for an item that has no price from `a` but is priced by `b`
- **THEN** the item's list status badge and tags are still shown

### Requirement: Each item shows how far the selected Source is from the lowest overall price
While a Source is selected and an item has a price from that Source, the item's Latest Price cell SHALL show a delta: the selected Source's price minus the item's lowest overall price, formatted as a signed dollar amount (for example "+$2.50"). When the selected Source's price equals the lowest overall price, including when another Source ties it, the cell SHALL show a "Lowest" marker in place of a zero delta. The lowest overall price used SHALL be the same value the All view shows for that item.

#### Scenario: Source above the lowest
- **WHEN** source `a` is selected, `a` prices an item at $12.00, and the lowest overall price is $9.50
- **THEN** the item's cell shows $12.00 with a delta of +$2.50

#### Scenario: Source is the lowest
- **WHEN** source `a` is selected and `a`'s price is the item's lowest overall price
- **THEN** the cell shows the price with a Lowest marker and no numeric delta

#### Scenario: Another source ties the lowest
- **WHEN** source `a` is selected, `a` and `b` both price the item at $9.50, and no source is cheaper
- **THEN** the cell shows a Lowest marker

#### Scenario: No delta in the All view
- **WHEN** no Source is selected
- **THEN** no delta or Lowest marker is shown on any item

### Requirement: The price history follows the selected Source
While a Source is selected, each item's price-history sparkline SHALL show the selected Source's history for that item. While All is selected, it SHALL show the history of the source currently supplying the lowest overall price, as before.

#### Scenario: Sparkline shows the selected Source's series
- **WHEN** source `a` is selected for an item whose lowest overall price comes from source `b`
- **THEN** the item's sparkline plots `a`'s price history, not `b`'s

### Requirement: The two filters and the tag filter combine
The Recently updated toggle, the Source filter and the tag filter SHALL all apply together, an item being shown only if it passes every active one. Changing one filter SHALL keep the other two as they were, including when the tag buttons and the tag "All" link are used.

#### Scenario: Toggle and Source apply together
- **WHEN** Recently updated is on and source `a` is selected
- **THEN** only items that have source `a` and the Updated status are shown

#### Scenario: Switching tag keeps the other filters
- **WHEN** Recently updated is on and source `a` is selected, and the operator chooses a tag
- **THEN** the list is limited to that tag and Recently updated and source `a` are still applied

### Requirement: Sort order carries across filter changes
The sort column and direction chosen on the `view_terms` table SHALL be carried in the page URL and SHALL be applied again after the tag filter, Source filter or Recently updated toggle changes, or the filters are cleared. A price sort SHALL order by the price currently displayed. An unrecognised sort value SHALL be ignored without an error.

#### Scenario: Choosing a Source keeps the price sort
- **WHEN** the operator sorts by Latest Price under All and then chooses source `a`
- **THEN** the Source view is immediately sorted by `a`'s price in the same direction

#### Scenario: Switching tag or toggling Recently updated keeps the sort
- **WHEN** the table is sorted and the operator chooses a tag or toggles Recently updated
- **THEN** the resulting list is sorted by the same column and direction

#### Scenario: Clearing filters keeps the sort
- **WHEN** the table is sorted and the operator clears the filters
- **THEN** the sort is still applied

#### Scenario: Sort survives a reload
- **WHEN** the operator sorts the table and reloads the page
- **THEN** the same sort is applied

#### Scenario: Unrecognised sort is ignored
- **WHEN** the page is requested with a sort value that names no sortable column
- **THEN** the list is shown in its default order with no error

### Requirement: Filters affect display only
The filters SHALL change only which items are shown and which price is displayed. They SHALL NOT change an item's stored data, its list status badge, how any price is computed, or the set of items updated by the "Update All Active" action. An item's status badges (Updated, Stale, Failed, last-checked) SHALL describe the item's latest run across all its sources, regardless of the selected Source.

#### Scenario: Update All Active ignores the filters
- **WHEN** a filter hides some active items and the operator runs "Update All Active"
- **THEN** every active item is updated, including the hidden ones

#### Scenario: Badge stays item-level under a Source
- **WHEN** source `a` is selected for an item whose latest run stored a new price only from source `b`
- **THEN** the item still shows the Updated badge
