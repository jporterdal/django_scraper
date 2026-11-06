## MODIFIED Requirements

### Requirement: Writes are denied unless explicitly allowlisted
While demo mode is enabled, the system SHALL reject every request with an unsafe HTTP method (anything other than GET, HEAD or OPTIONS) unless it targets an action on the demo allowlist. The allowlist SHALL contain only:
- creating, editing and deleting visitor-created items and their item-sources
- bulk add
- bulk edit
- applying changes on the single-item patterns page, for visitor-created items
- creating, editing and deleting visitor-created tags
- the metadata actions on visitor-created items
- triggering a price update

Any action not on the allowlist, including actions added to the app in future, SHALL be rejected by default with a forbidden response, and no data SHALL change.

#### Scenario: Unlisted write is rejected
- **WHEN** a visitor submits the form to create, edit or delete a Source, or to create, edit or delete a Schedule
- **THEN** the system returns forbidden and no Source or Schedule is changed

#### Scenario: Allowlisted write succeeds
- **WHEN** a visitor submits a valid form to create a new item
- **THEN** the item is created

#### Scenario: Patterns page changes a visitor-created item
- **WHEN** a visitor applies a change on the patterns page of an item they created
- **THEN** the change is saved

#### Scenario: Patterns page refuses seeded items
- **WHEN** a visitor opens or submits the patterns page of a seeded demo item
- **THEN** the request is refused with the existing protected-item message, and no data changes

### Requirement: Title patterns are restricted to a preset list
While demo mode is enabled, title include and exclude patterns SHALL only be chosen from a preset list of demo patterns. The system SHALL NOT offer free-text pattern entry anywhere, including the single-item forms and the bulk-edit workspace, and the single-item patterns page. Any submitted pattern that is not in the preset list SHALL be rejected with a validation error, and the submission SHALL save nothing.

#### Scenario: Visitor picks a preset pattern
- **WHEN** a visitor adds a preset exclude pattern to an item-source of their own item
- **THEN** the pattern is saved and later results matching it are excluded

#### Scenario: Arbitrary regex is rejected
- **WHEN** a request submits a pattern that is not in the preset list (for example `(a+)+$`) for any pattern field
- **THEN** the form reports a validation error and no pattern is saved

#### Scenario: Bulk edit has no free-text pattern entry
- **WHEN** a visitor opens the bulk-edit workspace
- **THEN** each Source's pattern section offers add, remove or leave-unchanged controls for preset patterns only, with no free-text pattern box

#### Scenario: Patterns page has no free-text pattern entry
- **WHEN** a visitor opens the patterns page of an item they created
- **THEN** each group, including All sources, offers add, remove or leave-unchanged controls for preset patterns only, with no free-text pattern box and no regex help

#### Scenario: Require all stays available in demo mode
- **WHEN** a visitor changes the Require all setting on the patterns page or single-source form of an item they created
- **THEN** the setting is saved, since it involves no visitor-authored regex
