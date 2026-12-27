## ADDED Requirements

### Requirement: A Source-scoped list price is that source's own latest known price
When the `view_terms` list is limited to one Source, the price and title shown for an item SHALL be that Source's own latest known price for the item, resolved exactly as that Source's contribution to the cross-source minimum is resolved: per title-thread, currently-matching rows only, current in-stock state, cheapest then alphabetically-first title among ties. The Source-scoped price and the default Latest price SHALL therefore never disagree: for the Source that supplies an item's lowest overall price, the two values and titles are identical.

#### Scenario: Source-scoped price matches the default for the winning source
- **WHEN** source `a` supplies an item's lowest overall price and the list is limited to `a`
- **THEN** the item's price and title are the same as the default view's Latest price and title

#### Scenario: Out-of-stock thread is not shown as the Source's price
- **WHEN** the list is limited to source `a` and `a`'s only thread for an item is currently out of stock
- **THEN** the item shows no price for `a`, not the thread's older in-stock price

#### Scenario: Excluded rows are not used
- **WHEN** the list is limited to source `a` and `a`'s newest in-stock result no longer matches the item's current relevance criteria but an earlier one does
- **THEN** the item's price is the earlier, still-matching result's price
