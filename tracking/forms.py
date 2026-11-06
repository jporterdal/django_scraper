import json
import re
from collections import defaultdict

from django import forms
from django.conf import settings
from django.db import transaction
from django.db.models.functions import Lower
from django.forms import BaseFormSet, formset_factory

from .demo import dataset as demo_dataset
from .demo import is_demo
from .demo.protection import is_protected
from .metadata import request_metadata_refresh, sync_metadata_after_save
from .metadata_providers import get_metadata_providers
from .models import (
    ItemSource,
    SearchableItem,
    Source,
    Tag,
    UpdateSchedule,
    expected_value_activity_for_items,
    observed_values_for_item,
    source_pattern_groups_for_items,
    tag_activity_for_items,
    vendor_scoped_suggestions_for_items,
)
from .parsers import sources as parser_registry
from .ratelimit import PROFILE_CHOICES as rate_limit_profile_choices

# Sentinels for BulkEditItemsForm's per-field tri-state-or-wider choices —
# distinct from every field's normal blank/false/empty value, so a partial
# bulk-edit round only touches fields the operator explicitly set (see
# design.md Decision 3). BULK_EDIT_CLEAR is its own sentinel (not "") because
# a plain ChoiceField can't otherwise distinguish "explicitly selected blank"
# from "field absent from this POST" — both collapse to "" in cleaned_data.
BULK_EDIT_LEAVE = "__leave__"
BULK_EDIT_CLEAR = "__clear__"

# One tri-state control per row (tag, or expected_* vendor/manual value) —
# add / remove / leave unchanged, defaulting to leave unchanged (design.md
# Decision 9). Field names are name-spaced per prefix below so each row gets
# its own radio group.
BULK_EDIT_TRISTATE_CHOICES = [
    (BULK_EDIT_LEAVE, "Unchanged"),
    ("add", "Add"),
    ("remove", "Remove"),
]
TAG_STATE_PREFIX = "tag_state:"
EXPECTED_PRODUCT_LINE_STATE_PREFIX = "expected_product_line_state:"
EXPECTED_CATEGORY_STATE_PREFIX = "expected_category_state:"

# Search-patterns section (design.md Decision 10): one tri-state row per
# pattern already configured somewhere in the selection, name-spaced per
# (Source, field) via the same (source_key, value)-pair JSON encoding
# above, plus one free-text manual-add textarea per (Source, field) — the
# structural analogue of "Manual entry" for a field with no
# ObservedCategoryValue-style suggestion fallback.
SOURCE_INCLUDE_STATE_PREFIX = "source_include_state:"
SOURCE_EXCLUDE_STATE_PREFIX = "source_exclude_state:"
SOURCE_INCLUDE_MANUAL_PREFIX = "source_include_manual:"
SOURCE_EXCLUDE_MANUAL_PREFIX = "source_exclude_manual:"

# Single-item patterns page. All sources fields have their own names, so they
# can't collide with a Source key, and a per-source Require all checkbox sits
# beside the rows above.
ALL_SOURCES_INCLUDE_STATE_PREFIX = "all_sources_include_state:"
ALL_SOURCES_EXCLUDE_STATE_PREFIX = "all_sources_exclude_state:"
ALL_SOURCES_INCLUDE_MANUAL_FIELD = "all_sources_include_manual"
ALL_SOURCES_EXCLUDE_MANUAL_FIELD = "all_sources_exclude_manual"
ALL_SOURCES_REQUIRE_ALL_FIELD = "all_sources_require_all"
SOURCE_REQUIRE_ALL_PREFIX = "source_require_all:"
REQUIRE_ALL_ON = "require_all"
REQUIRE_ALL_OFF = "match_any"

# Sentinel for BulkAddItemsForm "No tag" choice (distinct from unchosen "").
BULK_ADD_TAG_NONE = "__none__"
BULK_ADD_MAX_TERMS = 200
BULK_ADD_TERM_MAX_LENGTH = 125


BASE_SEARCH_URL_HELP_TEXT = (
    "Search URL or API endpoint. For GET sources, include {term} where the "
    "URL-encoded query belongs (e.g. https://example.com/search?q={term}). "
    "For POST sources, {term} is optional — the query usually lives in the "
    "request body template instead."
)

HTTP_METHOD_HELP_TEXT = (
    "GET sends the search term in the URL; POST sends it in the JSON body "
    "template below."
)

REQUEST_BODY_TEMPLATE_HELP_TEXT = (
    "JSON object used as the POST request body. Put {term} in string values "
    "for the search query (plain text, not URL-encoded). Leave empty or {} "
    "for GET sources."
)

REQUEST_HEADERS_HELP_TEXT = (
    "JSON object of extra HTTP headers (e.g. Accept, Origin, Referer). Use "
    "{term} in string values where a header should reflect the current search "
    "query — it is URL-encoded the same way as in GET search URLs (e.g. "
    "Referer: https://example.com/search?q={term})."
)

MAX_PAGES_HELP_TEXT = (
    "Maximum search result pages to fetch per item-source (1 = single page). "
    "POST sources always fetch a single page regardless of this setting."
)


INCLUDE_HELP_TEXT = (
    "One regex per line. A result is kept if it matches at least one include "
    "pattern, or every one with Require all ticked (leave empty to allow all). "
    "Patterns are case-insensitive and match "
    "anywhere in the title. "
    "Examples — include: Lightning Bolt · \\(NM\\) · MSI.*5070 · RTX 5070"
)

EXCLUDE_HELP_TEXT = (
    "One regex per line. A result is dropped if it matches any exclude pattern "
    "(excludes win over includes). Plain words match as substrings (Foil matches "
    "[Foil]); use \\[Beatdown\\] for a literal bracket and \\b...\\b for word "
    "boundaries. "
    "Examples — exclude: Foil · Japanese · \\bJP\\b · \\bTi\\b · Refurb"
)

REQUIRE_ALL_LABEL = "Require all Include patterns"

REQUIRE_ALL_HELP_TEXT = (
    "Every Include pattern must match, instead of at least one. Put either/or "
    "alternatives on one line, such as Foil|Etched."
)

EXPECTED_PRODUCT_LINE_HELP_TEXT = (
    "One row per distinct value, labeled by vendor or 'Manual entry'. Check "
    "any that apply; uncheck to remove. A checked vendor row disambiguates "
    "only that vendor's results; a 'Manual entry' row applies to every "
    "vendor configured for this item. Leave everything unchecked/empty to "
    "skip this check."
)

EXPECTED_PRODUCT_LINE_MANUAL_HELP_TEXT = (
    "One new value per line, for anything not covered by a row above (e.g. "
    "a different vendor's own wording for the same product line). Added as "
    "'Manual entry' rows, applying to every vendor configured for this item."
)

EXPECTED_CATEGORY_HELP_TEXT = (
    "One row per distinct value, labeled by vendor or 'Manual entry'. Check "
    "any that apply; uncheck to remove. A checked vendor row narrows only "
    "that vendor's results; a 'Manual entry' row applies to every vendor "
    "configured for this item. Independent of expected product line. Leave "
    "everything unchecked/empty to skip this check."
)

EXPECTED_CATEGORY_MANUAL_HELP_TEXT = (
    "One new value per line, for anything not covered by a row above. "
    "Added as 'Manual entry' rows, applying to every vendor configured for "
    "this item."
)

PINNED_URL_HELP_TEXT = (
    "When set, the scraper fetches this URL directly with GET instead of building "
    "a search URL from the source template. Use for stubborn listings where search "
    "does not return the right result. The source's parser must be able to parse "
    "the pinned endpoint's response."
)

METADATA_PROVIDER_HELP_TEXT = (
    "Optional external metadata provider (e.g. Scryfall) to enrich this item "
    "with a thumbnail, description, and link. Leave as None to disable. "
    "Changing this resets any previously fetched metadata and re-fetches."
)


def _lines_to_list(raw):
    """Split textarea input into a list of patterns, dropping blank lines."""
    return [line.strip() for line in (raw or "").splitlines() if line.strip()]


def _list_to_lines(value):
    """Join a stored JSON list into newline-separated text for display."""
    if isinstance(value, (list, tuple)):
        return "\n".join(str(p) for p in value)
    return value or ""


def _validate_regex_patterns(patterns):
    """Raise a form ``ValidationError`` on the first invalid regex in ``patterns``.

    Shared by ``ItemSourceForm`` (single-item include/exclude textareas) and
    ``BulkEditItemsForm`` (per-Source manual-add textareas, design.md
    Decision 10) so both surface the same error wording without duplicating
    the check.
    """
    if is_demo():
        # Demo mode accepts only the preset patterns: no visitor-authored
        # regex ever reaches re.search (demo-mode spec).
        preset = set(demo_dataset.preset_pattern_values())
        for pattern in patterns:
            if pattern not in preset:
                raise forms.ValidationError(
                    f"Only the demo's preset patterns can be used; {pattern!r} isn't one of them."
                )
    for pattern in patterns:
        try:
            re.compile(pattern)
        except re.error as exc:
            raise forms.ValidationError(
                f"Invalid regex pattern {pattern!r}: {exc}"
            )


def _demo_pattern_choices():
    return [(pattern, f"{label} ({pattern})") for pattern, label in demo_dataset.preset_patterns()]


def _apply_bootstrap_form_classes(form):
    """Add Bootstrap widget classes to every field on a form.

    ``CheckboxSelectMultiple``/``RadioSelect`` are skipped: Django applies a
    widget's ``attrs["class"]`` to both the outer options container *and*
    each individual `<input>`, so forcing "form-check-input" here would also
    land on the container div and shrink it to Bootstrap's 1em checkbox
    dimensions. Left unstyled; their containing markup supplies structure
    instead (see ``searchableitem_form.html``'s scrollable wrapper).
    """
    for field in form.fields.values():
        widget = field.widget
        if isinstance(widget, (forms.CheckboxSelectMultiple, forms.RadioSelect)):
            continue
        if isinstance(widget, forms.CheckboxInput):
            css = "form-check-input"
        elif isinstance(widget, (forms.Select, forms.SelectMultiple)):
            css = "form-select"
        else:
            css = "form-control"
        existing = widget.attrs.get("class", "")
        widget.attrs["class"] = (existing + " " + css).strip()


def _suggestion_choice_value(source_key, value):
    """Encode a suggestion/stored-entry checkbox as a single form value.

    A checkbox's identity is the exact ``(source, value)`` pair it represents
    (``source=None`` for a manually-entered value), not the bare value alone —
    see expected-value-vendor-provenance design.md Decision 3. Reuses the
    ``json.dumps([source_key, value])`` encoding bulk-item-editing's own
    vendor-scoped suggestion checkboxes already established, rather than
    inventing a second scheme.
    """
    return json.dumps([source_key, value])


def _parse_suggestion_choice_value(raw):
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        return None
    if not isinstance(parsed, list) or len(parsed) != 2:
        return None
    return parsed[0], parsed[1]


def _suggestion_choices(instance, field_name):
    """One checkbox choice per (source, value) pair to display for ``field_name``.

    Includes every vendor-observed pair scoped to the item's configured
    sources, plus any pair already stored on the instance that isn't among
    those observations — a vendor-tagged entry whose vendor no longer
    reports that value, or a manually-entered (``source: None``) entry —
    so no stored entry is ever silently dropped from the form (design.md
    Decision 4). Not deduplicated across vendors: a value shared by two
    vendors still renders as two distinct, independently checkable rows.
    Grouped by vendor key, alphabetically within each group; manual
    ("Manual entry") rows sort last.
    """
    pairs = set()
    if instance is not None and instance.pk:
        pairs.update(observed_values_for_item(instance, field_name))
        pairs.update(
            (entry["source"], entry["value"])
            for entry in getattr(instance, f"expected_{field_name}")
        )

    def sort_key(pair):
        source_key, value = pair
        return (source_key is None, (source_key or "").lower(), value.lower())

    ordered = sorted(pairs, key=sort_key)
    return [
        (
            _suggestion_choice_value(source_key, value),
            f"{value} (Manual entry)" if source_key is None else f"{value} ({source_key})",
        )
        for source_key, value in ordered
    ]


def _merge_checked_and_manual(checked_choice_values, manual_text):
    """Combine checked (source, value) checkboxes with newly added manual lines.

    Every checked box already carries its own exact vendor (or ``None`` for
    a "Manual entry" row); every manual textarea line becomes a new
    ``source: None`` entry. Deduplicates by exact ``(value, source)`` pair
    equality, preserving first-occurrence order — not by value alone (design.md
    Decision 5).
    """
    pairs = []
    for raw in checked_choice_values or []:
        parsed = _parse_suggestion_choice_value(raw)
        if parsed is not None:
            pairs.append(tuple(parsed))
    pairs.extend((None, value) for value in _lines_to_list(manual_text))

    seen = set()
    result = []
    for source_key, value in pairs:
        key = (source_key, value)
        if key in seen:
            continue
        seen.add(key)
        result.append({"value": value, "source": source_key})
    return result


class SearchableItemForm(forms.ModelForm):
    """Form for editing a SearchableItem (search term, priority, active, tags).

    ``expected_product_line``/``expected_category`` are list-valued model
    fields (each entry a ``{"value", "source"}`` pair), each backed here by
    two form fields: a checkbox group with one row per distinct ``(source,
    value)`` pair — vendor-labeled suggestions from ``ObservedCategoryValue``
    plus every already-stored pair, so a stale vendor entry or an existing
    "Manual entry" row is never silently dropped — and a manual free-text
    textarea used only to add brand-new values (always stored with
    ``source: None``). Neither model field is bound directly; both are
    assembled from the two form fields in ``save()``.
    """

    expected_product_line_suggestions = forms.MultipleChoiceField(
        required=False,
        widget=forms.CheckboxSelectMultiple,
        label="Expected product line",
        help_text=EXPECTED_PRODUCT_LINE_HELP_TEXT,
    )
    expected_product_line_manual = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={"rows": 2}),
        label="Add expected product line value(s)",
        help_text=EXPECTED_PRODUCT_LINE_MANUAL_HELP_TEXT,
    )
    expected_category_suggestions = forms.MultipleChoiceField(
        required=False,
        widget=forms.CheckboxSelectMultiple,
        label="Expected category",
        help_text=EXPECTED_CATEGORY_HELP_TEXT,
    )
    expected_category_manual = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={"rows": 2}),
        label="Add expected category value(s)",
        help_text=EXPECTED_CATEGORY_MANUAL_HELP_TEXT,
    )
    metadata_provider_key = forms.ChoiceField(
        required=False,
        label="Metadata provider",
        help_text=METADATA_PROVIDER_HELP_TEXT,
    )

    class Meta:
        model = SearchableItem
        fields = ["text", "priority", "active", "tags", "metadata_provider_key"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _apply_bootstrap_form_classes(self)

        self.fields["metadata_provider_key"].choices = [
            ("", "None"),
            *((key, key) for key in get_metadata_providers()),
        ]

        instance = getattr(self, "instance", None)
        self.fields["expected_product_line_suggestions"].choices = _suggestion_choices(
            instance, "product_line"
        )
        self.fields["expected_category_suggestions"].choices = _suggestion_choices(
            instance, "category"
        )

        if instance is not None and instance.pk:
            self.initial["expected_product_line_suggestions"] = [
                _suggestion_choice_value(entry["source"], entry["value"])
                for entry in instance.expected_product_line
            ]
            self.initial["expected_category_suggestions"] = [
                _suggestion_choice_value(entry["source"], entry["value"])
                for entry in instance.expected_category
            ]

    def save(self, commit=True):
        instance = super().save(commit=False)
        instance.expected_product_line = _merge_checked_and_manual(
            self.cleaned_data.get("expected_product_line_suggestions"),
            self.cleaned_data.get("expected_product_line_manual"),
        )
        instance.expected_category = _merge_checked_and_manual(
            self.cleaned_data.get("expected_category_suggestions"),
            self.cleaned_data.get("expected_category_manual"),
        )
        provider_changed = "metadata_provider_key" in self.changed_data
        text_changed = "text" in self.changed_data
        if commit:
            instance.save()
            self.save_m2m()
            sync_metadata_after_save(
                instance, provider_changed=provider_changed, text_changed=text_changed
            )
        return instance


class SearchableItemCreateForm(SearchableItemForm):
    """Create view: search text plus the optional expected product-line/category."""

    class Meta(SearchableItemForm.Meta):
        fields = ["text", "metadata_provider_key"]


class ItemSourceForm(forms.ModelForm):
    """Form for editing an ItemSource, including include/exclude title patterns.

    The pattern fields are backed by JSONField lists on the model, but presented
    here as textareas (one regex per line). Conversion between the newline text
    and the JSON list happens in __init__ (list -> text) and clean_* (text -> list).
    """

    title_include_patterns = forms.CharField(
        widget=forms.Textarea(attrs={"rows": 4}),
        required=False,
        help_text=INCLUDE_HELP_TEXT,
        label="Include patterns",
    )
    title_exclude_patterns = forms.CharField(
        widget=forms.Textarea(attrs={"rows": 4}),
        required=False,
        help_text=EXCLUDE_HELP_TEXT,
        label="Exclude patterns",
    )

    class Meta:
        model = ItemSource
        fields = [
            "source",
            "url_suffix",
            "pinned_url",
            "title_include_patterns",
            "title_include_require_all",
            "title_exclude_patterns",
        ]
        labels = {
            "title_include_require_all": REQUIRE_ALL_LABEL,
        }
        help_texts = {
            "pinned_url": PINNED_URL_HELP_TEXT,
            "title_include_require_all": REQUIRE_ALL_HELP_TEXT,
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if is_demo():
            self._use_demo_fields()
        _apply_bootstrap_form_classes(self)

        # ModelForm pre-populates self.initial from the instance with the raw
        # JSON lists; convert those to newline-joined text for the textareas.
        instance = getattr(self, "instance", None)
        if instance is not None and instance.pk and not is_demo():
            self.initial["title_include_patterns"] = _list_to_lines(
                instance.title_include_patterns
            )
            self.initial["title_exclude_patterns"] = _list_to_lines(
                instance.title_exclude_patterns
            )

    def _use_demo_fields(self):
        """Demo mode: no URL overrides, and patterns picked from the presets only."""
        del self.fields["url_suffix"]
        del self.fields["pinned_url"]
        for name, label in (
            ("title_include_patterns", "Include patterns"),
            ("title_exclude_patterns", "Exclude patterns"),
        ):
            self.fields[name] = forms.MultipleChoiceField(
                choices=_demo_pattern_choices(),
                required=False,
                widget=forms.CheckboxSelectMultiple,
                label=label,
                help_text="The demo offers a fixed set of preset patterns.",
            )

    def _clean_patterns(self, field_name):
        value = self.cleaned_data.get(field_name)
        if isinstance(value, (list, tuple)):
            patterns = list(value)
        else:
            patterns = _lines_to_list(value)
        _validate_regex_patterns(patterns)
        return patterns

    def save(self, commit=True):
        if is_demo():
            self.instance.url_suffix = ""
            self.instance.pinned_url = ""
        return super().save(commit=commit)

    def clean_title_include_patterns(self):
        return self._clean_patterns("title_include_patterns")

    def clean_title_exclude_patterns(self):
        return self._clean_patterns("title_exclude_patterns")


class SourceForm(forms.ModelForm):
    """Form for creating/editing a Source, including the parser selector.

    ``parser_key`` is a dropdown populated from the parser registry so users
    can only pick a registered parser. On the edit form ``key`` (the primary
    key) is disabled since it can't change once rows reference it.
    """

    parser_key = forms.ChoiceField(
        choices=[(k, k) for k in parser_registry],
        label="Parser",
        help_text="Which registered parser handles responses from this source.",
    )

    rate_limit_profile = forms.ChoiceField(
        choices=rate_limit_profile_choices,
        required=False,
        label="Rate-limit profile",
        help_text=(
            "How this source's rate-limit budget is extracted and paced. "
            "Leave as 'None' for fixed-delay pacing (the default for HTML sources)."
        ),
    )

    class Meta:
        model = Source
        fields = [
            "key",
            "name",
            "parser_key",
            "rate_limit_profile",
            "http_method",
            "base_search_url",
            "request_body_template",
            "request_headers",
            "page_size",
            "max_pages",
        ]
        widgets = {
            "request_body_template": forms.Textarea(attrs={"rows": 10}),
            "request_headers": forms.Textarea(attrs={"rows": 4}),
        }
        help_texts = {
            "base_search_url": BASE_SEARCH_URL_HELP_TEXT,
            "http_method": HTTP_METHOD_HELP_TEXT,
            "request_body_template": REQUEST_BODY_TEMPLATE_HELP_TEXT,
            "request_headers": REQUEST_HEADERS_HELP_TEXT,
            "max_pages": MAX_PAGES_HELP_TEXT,
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _apply_bootstrap_form_classes(self)

        for name in ("request_body_template", "request_headers"):
            widget = self.fields[name].widget
            widget.attrs["class"] = (widget.attrs.get("class", "") + " font-monospace").strip()

        self.fields["page_size"].required = False
        self.fields["max_pages"].required = False

        # key is the primary key: allow it on create, lock it on edit.
        instance = getattr(self, "instance", None)
        if instance is not None and instance.pk:
            self.fields["key"].disabled = True
            self.fields["key"].help_text = "The key cannot be changed once created."

    def clean(self):
        cleaned = super().clean()
        if cleaned is None:
            return cleaned

        url = cleaned.get("base_search_url", "")
        http_method = cleaned.get("http_method", Source.HttpMethod.GET)
        if http_method != Source.HttpMethod.POST and "{term}" not in url:
            self.add_error(
                "base_search_url",
                "The search URL must contain '{term}' so the query can be inserted.",
            )
        return cleaned


ANCHOR_TIME_HELP_TEXT = (
    "Reference time-of-day (America/Halifax). Daily runs once at this time; "
    "Twice Daily runs at this time and again 12 hours later; Hourly uses only "
    "the minute — that many minutes past each hour."
)


class UpdateScheduleForm(forms.ModelForm):
    """Form for creating/editing an ``UpdateSchedule``.

    ``frequency`` is rendered as a plain ``<select>`` over the preset
    ``Frequency`` choices ("Hourly" / "Twice Daily" / "Daily") — the default
    widget for a ``TextChoices`` field. There is deliberately no free-form
    cron/interval field; the cadence is always one of the presets.
    """

    class Meta:
        model = UpdateSchedule
        fields = ["name", "frequency", "anchor_time", "tag", "enabled"]
        widgets = {
            "anchor_time": forms.TimeInput(
                attrs={"type": "time"}, format="%H:%M"
            ),
        }
        help_texts = {
            "anchor_time": ANCHOR_TIME_HELP_TEXT,
            "frequency": "How often this scrape runs.",
            "tag": "Limit runs to active items with this tag. Leave blank for all active items.",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        # "All active items" reads better than the default empty label for the
        # optional tag scope.
        self.fields["tag"].empty_label = "All active items"
        _apply_bootstrap_form_classes(self)


class BulkAddItemsForm(forms.Form):
    """Form for creating many SearchableItems from a multiline term list."""

    tag = forms.ChoiceField(
        choices=[],  # populated in __init__
        required=True,
        label="Tag",
    )
    search_terms = forms.CharField(
        widget=forms.Textarea(
            attrs={
                "rows": 12,
                "title": f"Maximum {BULK_ADD_MAX_TERMS} search terms per submission",
            }
        ),
        help_text=(
            f"One search term per line. Maximum {BULK_ADD_MAX_TERMS} terms."
        ),
        label="Search terms",
    )
    priority = forms.TypedChoiceField(
        choices=SearchableItem.Priority.choices,
        coerce=int,
        initial=SearchableItem.Priority.B,
        label="Priority",
    )
    allow_duplicate_text = forms.BooleanField(
        required=False,
        initial=False,
        label="Add terms even if entries exist with identical text (leave unchecked to verify no duplication of text)",
    )
    metadata_provider_key = forms.ChoiceField(
        required=False,
        label="Metadata provider",
        help_text=METADATA_PROVIDER_HELP_TEXT,
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        tag_choices = [
            ("", "--- Choice Required ---"),
            (BULK_ADD_TAG_NONE, "No tag"),
        ]
        tag_choices.extend(
            (str(pk), name)
            for pk, name in Tag.objects.order_by("name").values_list("pk", "name")
        )
        self.fields["tag"].choices = tag_choices
        self.fields["metadata_provider_key"].choices = [
            ("", "None"),
            *((key, key) for key in get_metadata_providers()),
        ]
        max_terms = self.max_terms()
        if max_terms != BULK_ADD_MAX_TERMS:
            self.fields["search_terms"].help_text = (
                f"One search term per line. Maximum {max_terms} terms in the demo."
            )
            self.fields["search_terms"].widget.attrs["title"] = (
                f"Maximum {max_terms} search terms per submission"
            )
        _apply_bootstrap_form_classes(self)

    @staticmethod
    def max_terms():
        return settings.DEMO_BULK_ADD_MAX_TERMS if is_demo() else BULK_ADD_MAX_TERMS

    def clean_tag(self):
        value = self.cleaned_data["tag"]
        if value == BULK_ADD_TAG_NONE:
            return None
        try:
            return Tag.objects.get(pk=value)
        except (Tag.DoesNotExist, ValueError, TypeError):
            raise forms.ValidationError("Select a valid tag or No tag.")

    def clean_search_terms(self):
        raw = self.cleaned_data.get("search_terms") or ""
        terms = [line.strip() for line in raw.splitlines() if line.strip()]
        if not terms:
            raise forms.ValidationError("Enter at least one search term.")
        max_terms = self.max_terms()
        if len(terms) > max_terms:
            raise forms.ValidationError(
                f"At most {max_terms} search terms are allowed."
            )
        for term in terms:
            if len(term) > BULK_ADD_TERM_MAX_LENGTH:
                raise forms.ValidationError(
                    f"Each term must be at most {BULK_ADD_TERM_MAX_LENGTH} "
                    f"characters (too long: {term[:40]!r}…)."
                )
        seen_lower = set()
        for term in terms:
            key = term.casefold()
            if key in seen_lower:
                raise forms.ValidationError(
                    f"Duplicate term in the list (case-insensitive): {term!r}."
                )
            seen_lower.add(key)
        return terms

    def clean(self):
        cleaned = super().clean()
        if cleaned is None:
            return cleaned

        terms = cleaned.get("search_terms")
        allow_duplicate_text = cleaned.get("allow_duplicate_text")
        if terms and not allow_duplicate_text:
            term_by_lower = {}
            for term in terms:
                term_by_lower.setdefault(term.lower(), term)
            existing_lowers = set(
                SearchableItem.objects.annotate(text_lower=Lower("text"))
                .filter(text_lower__in=list(term_by_lower.keys()))
                .values_list("text_lower", flat=True)
            )
            collisions = [
                term_by_lower[low]
                for low in term_by_lower
                if low in existing_lowers
            ]
            if collisions:
                listed = ", ".join(repr(t) for t in collisions)
                raise forms.ValidationError(
                    f"The following terms already exist: {listed}."
                )
        return cleaned


class BaseItemSourceFormSet(BaseFormSet):
    """Formset of ItemSourceForm rows; sources must be unique among filled rows."""

    def clean(self):
        if any(self.errors):
            return
        seen = set()
        for form in self.forms:
            if self.can_delete and self._should_delete_form(form):
                continue
            if not form.cleaned_data:
                continue
            source = form.cleaned_data.get("source")
            if not source:
                continue
            source_id = source.pk
            if source_id in seen:
                raise forms.ValidationError(
                    "Each source may only be selected once."
                )
            seen.add(source_id)


ItemSourceFormSet = formset_factory(
    ItemSourceForm,
    formset=BaseItemSourceFormSet,
    extra=1,
    can_delete=True,
)


def create_items_from_bulk_add(terms, tag, priority, source_forms, metadata_provider_key=""):
    """Atomically create SearchableItems (and optional ItemSources) from bulk add.

    ``source_forms`` should be validated ``ItemSourceForm`` instances. Empty or
    deleted rows are skipped. A non-blank ``metadata_provider_key`` is applied
    to every created item and requests a metadata refresh for each (task 3.4).
    Returns the list of created ``SearchableItem``s.
    """
    created = []
    with transaction.atomic():
        for term in terms:
            item = SearchableItem.objects.create(
                text=term, priority=priority, metadata_provider_key=metadata_provider_key
            )
            if tag is not None:
                item.tags.add(tag)
            for form in source_forms:
                data = getattr(form, "cleaned_data", None) or {}
                if data.get("DELETE"):
                    continue
                source = data.get("source")
                if not source:
                    continue
                ItemSource.objects.create(
                    item=item,
                    source=source,
                    url_suffix="" if is_demo() else data.get("url_suffix") or "",
                    pinned_url="" if is_demo() else data.get("pinned_url") or "",
                    title_include_patterns=data.get("title_include_patterns") or [],
                    title_include_require_all=bool(data.get("title_include_require_all")),
                    title_exclude_patterns=data.get("title_exclude_patterns") or [],
                )
            if metadata_provider_key:
                request_metadata_refresh(item)
            created.append(item)
    return created


def _bulk_edit_suggestion_choice_value(source_key, value):
    """Encode a vendor-scoped suggestion choice as a single form value.

    Bulk edit needs to know which vendor a checked suggestion came from (to
    resolve the correct item subset at apply time), unlike the single-item
    form's suggestion checkboxes, which only ever reconcile against one
    item's own list and so can get away with a bare value string.
    """
    return json.dumps([source_key, value])


def _parse_bulk_edit_suggestion_choice_value(raw):
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        return None
    if not isinstance(parsed, list) or len(parsed) != 2:
        return None
    return parsed[0], parsed[1]


class SourcePatternFormMixin:
    """Pattern rows and free-text boxes shared by Bulk Edit and the patterns page.

    The host form sets ``self.item_ids`` before building groups, and lists its
    free-text pattern fields in ``pattern_manual_prefixes``.
    """

    pattern_manual_prefixes = (SOURCE_INCLUDE_MANUAL_PREFIX, SOURCE_EXCLUDE_MANUAL_PREFIX)

    def _add_tristate_field(self, name):
        self.fields[name] = forms.ChoiceField(
            choices=BULK_EDIT_TRISTATE_CHOICES,
            required=False,
            initial=BULK_EDIT_LEAVE,
            widget=forms.RadioSelect,
        )
        return {"field_name": name, "selected": self[name].value() or BULK_EDIT_LEAVE}

    def _add_pattern_manual_field(self, name):
        self.fields[name] = forms.CharField(
            required=False,
            widget=forms.Textarea(
                attrs={"rows": 3, "placeholder": "Add new pattern(s), one per line"}
            ),
        )

    def _build_source_pattern_groups(self):
        """One group per Source configured in the selection (design.md
        Decision 10): a tri-state row per already-configured pattern for
        each of Include/Exclude, plus a free-text manual-add textarea per
        (Source, field) since patterns have no suggestion-fallback source.
        """
        groups = []
        demo = is_demo()
        presets = demo_dataset.preset_pattern_values() if demo else ()
        for group in source_pattern_groups_for_items(self.item_ids):
            source_key = group["source"].pk
            if demo:
                # Offer every preset as a row, even ones no selected item has yet.
                for key in ("include_patterns", "exclude_patterns"):
                    present = {pattern for pattern, _count in group[key]}
                    group[key] = list(group[key]) + [
                        (pattern, 0) for pattern in presets if pattern not in present
                    ]

            include_rows = []
            for pattern, count in group["include_patterns"]:
                row = self._add_tristate_field(
                    SOURCE_INCLUDE_STATE_PREFIX
                    + _bulk_edit_suggestion_choice_value(source_key, pattern)
                )
                row["value"] = pattern
                row["count"] = count
                # Only items with this Source's ItemSource configured could
                # ever have this pattern active.
                row["total"] = group["item_count"]
                include_rows.append(row)

            exclude_rows = []
            for pattern, count in group["exclude_patterns"]:
                row = self._add_tristate_field(
                    SOURCE_EXCLUDE_STATE_PREFIX
                    + _bulk_edit_suggestion_choice_value(source_key, pattern)
                )
                row["value"] = pattern
                row["count"] = count
                row["total"] = group["item_count"]
                exclude_rows.append(row)

            if demo:
                groups.append({
                    "source": group["source"],
                    "item_count": group["item_count"],
                    "include_rows": include_rows,
                    "exclude_rows": exclude_rows,
                    "include_manual_field": None,
                    "exclude_manual_field": None,
                })
                continue

            include_manual_name = f"{SOURCE_INCLUDE_MANUAL_PREFIX}{source_key}"
            exclude_manual_name = f"{SOURCE_EXCLUDE_MANUAL_PREFIX}{source_key}"
            self._add_pattern_manual_field(include_manual_name)
            self._add_pattern_manual_field(exclude_manual_name)

            groups.append({
                "source": group["source"],
                "item_count": group["item_count"],
                "include_rows": include_rows,
                "exclude_rows": exclude_rows,
                "include_manual_field": self[include_manual_name],
                "exclude_manual_field": self[exclude_manual_name],
            })
        return groups

    def clean(self):
        """Validate every free-text pattern field as regex.

        These are dynamically named, and most can't have a per-field
        ``clean_<name>`` method (the name contains a colon), so validation lives
        here instead. An invalid line is reported against its own field without
        touching any other field's lines.
        """
        cleaned = super().clean()
        if cleaned is None:
            return cleaned
        for field_name, value in list(cleaned.items()):
            if not field_name.startswith(self.pattern_manual_prefixes):
                continue
            try:
                _validate_regex_patterns(_lines_to_list(value))
            except forms.ValidationError as exc:
                self.add_error(field_name, exc)
        return cleaned


class BulkEditItemsForm(SourcePatternFormMixin, forms.Form):
    """Combined bulk-edit form for the workspace; every field defaults to
    "leave unchanged" (see ``BULK_EDIT_LEAVE``), so an apply round only
    touches the fields the operator explicitly set away from that default.

    ``tags`` and ``expected_product_line``/``expected_category`` are each
    backed by dynamically-named tri-state fields added in ``__init__`` — one
    per ``Tag``, and one per vendor-scoped or "Manual entry" suggestion row
    (design.md Decision 9) — rather than static fields, since the row
    universe is computed per selection.
    """

    priority = forms.ChoiceField(choices=[], required=False, label="Priority")
    active = forms.ChoiceField(
        choices=[
            (BULK_EDIT_LEAVE, "Leave unchanged"),
            ("activate", "Activate"),
            ("deactivate", "Deactivate"),
        ],
        required=False,
        label="Active",
    )
    metadata_provider_key = forms.ChoiceField(
        choices=[],
        required=False,
        label="Metadata provider",
        help_text=METADATA_PROVIDER_HELP_TEXT,
    )

    def __init__(self, *args, item_ids=None, **kwargs):
        self.item_ids = list(item_ids or [])
        super().__init__(*args, **kwargs)

        self.fields["priority"].choices = [
            (BULK_EDIT_LEAVE, "Leave unchanged"),
            *((str(value), label) for value, label in SearchableItem.Priority.choices),
        ]
        self.fields["metadata_provider_key"].choices = [
            (BULK_EDIT_LEAVE, "Leave unchanged"),
            (BULK_EDIT_CLEAR, "Clear (no provider)"),
            *((key, key) for key in get_metadata_providers()),
        ]
        self.initial.setdefault("priority", BULK_EDIT_LEAVE)
        self.initial.setdefault("active", BULK_EDIT_LEAVE)
        self.initial.setdefault("metadata_provider_key", BULK_EDIT_LEAVE)

        self.tag_rows = self._build_tag_rows()
        self.product_line_groups = self._build_expected_state_groups(
            "product_line", EXPECTED_PRODUCT_LINE_STATE_PREFIX
        )
        self.category_groups = self._build_expected_state_groups(
            "category", EXPECTED_CATEGORY_STATE_PREFIX
        )
        self.source_pattern_groups = self._build_source_pattern_groups()

        _apply_bootstrap_form_classes(self)

    @property
    def leading_fields(self):
        """The plain (non-tri-state) fields, in display order.

        Kept distinct from ``self.fields`` because iterating the latter would
        also surface every dynamically-added tag/expected-value tri-state
        field, which the template renders separately via
        ``tag_rows``/``product_line_groups``/``category_groups``.
        """
        return [self["priority"], self["active"], self["metadata_provider_key"]]

    def _build_tag_rows(self):
        counts = tag_activity_for_items(self.item_ids)
        rows = []
        for tag in Tag.objects.order_by(Lower("name")):
            row = self._add_tristate_field(f"{TAG_STATE_PREFIX}{tag.pk}")
            row["tag"] = tag
            row["count"] = counts.get(tag.pk, 0)
            # Any selected item could have a tag — no Source-style scoping
            # narrows the denominator (design.md's "Active on X / Y items").
            row["total"] = len(self.item_ids)
            rows.append(row)
        return rows

    def _build_expected_state_groups(self, field_name, prefix):
        vendor_groups = vendor_scoped_suggestions_for_items(self.item_ids, field_name)
        activity = expected_value_activity_for_items(self.item_ids, field_name)

        groups = []
        for group in vendor_groups:
            source_key = group["source"].key
            rows = []
            for value in group["values"]:
                row = self._add_tristate_field(
                    prefix + _bulk_edit_suggestion_choice_value(source_key, value)
                )
                row["value"] = value
                row["count"] = activity.get((value, source_key), 0)
                # Only items with this vendor configured could ever have
                # this value — same scope as the group's own "N of M" count.
                row["total"] = group["item_count"]
                rows.append(row)
            groups.append(
                {
                    "label": source_key,
                    "item_count": group["item_count"],
                    "rows": rows,
                }
            )

        manual_values = sorted(
            {value for (value, source) in activity if source is None}
        )
        manual_rows = []
        for value in manual_values:
            row = self._add_tristate_field(
                prefix + _bulk_edit_suggestion_choice_value(None, value)
            )
            row["value"] = value
            row["count"] = activity.get((value, None), 0)
            # A manual entry's add applies to every selected item, regardless
            # of vendor configuration — no Source-style scoping narrows it.
            row["total"] = len(self.item_ids)
            manual_rows.append(row)
        if manual_rows:
            groups.append(
                {"label": "Manual entry", "item_count": None, "rows": manual_rows}
            )

        return groups

    def clean_priority(self):
        value = self.cleaned_data.get("priority")
        if not value or value == BULK_EDIT_LEAVE:
            return None
        return int(value)

    def clean_active(self):
        value = self.cleaned_data.get("active")
        if value == "activate":
            return True
        if value == "deactivate":
            return False
        return None

    def clean_metadata_provider_key(self):
        value = self.cleaned_data.get("metadata_provider_key")
        if not value or value == BULK_EDIT_LEAVE:
            return BULK_EDIT_LEAVE
        if value == BULK_EDIT_CLEAR:
            return ""
        return value


class ItemPatternsForm(SourcePatternFormMixin, forms.Form):
    """Include/Exclude patterns and Require all across one item's linked sources.

    Every row defaults to leave unchanged and every free-text box is empty, so a
    round only touches what the operator set. ``save`` is all-or-nothing, unlike
    Bulk Edit: this is one decision about one item, so a partial save would
    mislead.
    """

    pattern_manual_prefixes = SourcePatternFormMixin.pattern_manual_prefixes + (
        ALL_SOURCES_INCLUDE_MANUAL_FIELD,
        ALL_SOURCES_EXCLUDE_MANUAL_FIELD,
    )

    def __init__(self, *args, item, **kwargs):
        self.item = item
        self.item_ids = [item.pk]
        super().__init__(*args, **kwargs)

        # ``save`` works on its own freshly loaded rows, so these keep showing
        # saved state even after a rejected or failed round.
        self.item_sources = {
            item_source.source_id: item_source
            for item_source in ItemSource.objects.filter(item=item).select_related("item")
        }
        self.source_pattern_groups = [
            group
            for group in self._build_source_pattern_groups()
            if group["source"].pk in self.item_sources
        ]
        for group in self.source_pattern_groups:
            self._finish_source_group(group)
        self.all_sources_group = (
            self._build_all_sources_group() if len(self.source_pattern_groups) >= 2 else None
        )

        _apply_bootstrap_form_classes(self)

    def _finish_source_group(self, group):
        """Add a source's Require all checkbox, and hide its rows' item counts.

        A stored pattern on one source is always "1 / 1", so rows stay silent,
        except that demo rows also list unset presets and so mark stored ones.
        """
        item_source = self.item_sources[group["source"].pk]
        group["item_source"] = item_source
        demo = is_demo()
        for row in group["include_rows"] + group["exclude_rows"]:
            row["annotation"] = "Active" if demo and row["count"] else ""

        name = f"{SOURCE_REQUIRE_ALL_PREFIX}{group['source'].pk}"
        self.fields[name] = forms.BooleanField(
            required=False,
            initial=item_source.title_include_require_all,
            label=REQUIRE_ALL_LABEL,
            help_text=REQUIRE_ALL_HELP_TEXT,
        )
        group["require_all_field"] = self[name]

    def _build_all_sources_group(self):
        self.fields[ALL_SOURCES_REQUIRE_ALL_FIELD] = forms.ChoiceField(
            choices=[
                (BULK_EDIT_LEAVE, "Leave unchanged"),
                (REQUIRE_ALL_ON, "Require all"),
                (REQUIRE_ALL_OFF, "Match any"),
            ],
            required=False,
            initial=BULK_EDIT_LEAVE,
            label="Require all, for every source",
            help_text=REQUIRE_ALL_HELP_TEXT,
        )
        group = {
            "require_all_field": self[ALL_SOURCES_REQUIRE_ALL_FIELD],
            "include_rows": self._build_all_sources_rows(
                "include_rows", ALL_SOURCES_INCLUDE_STATE_PREFIX
            ),
            "exclude_rows": self._build_all_sources_rows(
                "exclude_rows", ALL_SOURCES_EXCLUDE_STATE_PREFIX
            ),
            "include_manual_field": None,
            "exclude_manual_field": None,
        }
        if not is_demo():
            self._add_pattern_manual_field(ALL_SOURCES_INCLUDE_MANUAL_FIELD)
            self._add_pattern_manual_field(ALL_SOURCES_EXCLUDE_MANUAL_FIELD)
            group["include_manual_field"] = self[ALL_SOURCES_INCLUDE_MANUAL_FIELD]
            group["exclude_manual_field"] = self[ALL_SOURCES_EXCLUDE_MANUAL_FIELD]
        return group

    def _build_all_sources_rows(self, rows_key, prefix):
        """One row per distinct pattern on any linked source, with its source count."""
        source_counts = {}
        for group in self.source_pattern_groups:
            for row in group[rows_key]:
                source_counts.setdefault(row["value"], 0)
                if row["count"]:
                    source_counts[row["value"]] += 1

        total = len(self.source_pattern_groups)
        rows = []
        for pattern, count in source_counts.items():
            row = self._add_tristate_field(
                prefix + _bulk_edit_suggestion_choice_value(None, pattern)
            )
            row["value"] = pattern
            row["annotation"] = f"On {count} / {total} sources"
            rows.append(row)
        return rows

    def clean(self):
        cleaned = super().clean()
        if is_demo():
            self._reject_non_preset_demo_submission()
        return cleaned

    def _reject_non_preset_demo_submission(self):
        """Fail the whole round if a demo request names a non-preset pattern.

        The demo has no free-text boxes or non-preset rows, so such a field isn't
        declared on this form and would otherwise just be ignored while the rest
        of the submission saved.
        """
        state_prefixes = (
            SOURCE_INCLUDE_STATE_PREFIX,
            SOURCE_EXCLUDE_STATE_PREFIX,
            ALL_SOURCES_INCLUDE_STATE_PREFIX,
            ALL_SOURCES_EXCLUDE_STATE_PREFIX,
        )
        patterns = []
        for key in self.data:
            if key.startswith(state_prefixes):
                pair = _parse_bulk_edit_suggestion_choice_value(key.partition(":")[2])
                if pair is not None and self.data.get(key) in ("add", "remove"):
                    patterns.append(pair[1])
            elif key.startswith(self.pattern_manual_prefixes):
                patterns.extend(_lines_to_list(self.data.get(key)))
        try:
            _validate_regex_patterns(patterns)
        except forms.ValidationError as exc:
            self.add_error(None, exc)

    def _expand_pattern_changes(self, state_prefix, manual_prefix, all_state_prefix, all_manual_field):
        """Turn one list's submitted fields into ``{source_key: (adds, removes)}``.

        All sources rows and boxes join every source's own sets. A pattern added
        to a source is never also removed from it, so an explicit add wins and the
        pattern keeps its place in the stored list.
        """
        cleaned = self.cleaned_data
        add_by_source, remove_by_source = _parse_source_pattern_states(cleaned, state_prefix)
        manual_by_source = _parse_source_pattern_manual(cleaned, manual_prefix)
        all_add, all_remove = _parse_source_pattern_states(cleaned, all_state_prefix)
        all_manual = _lines_to_list(cleaned.get(all_manual_field))

        changes = {}
        for source_key in self.item_sources:
            adds = [
                *sorted(all_add.get(None, ())),
                *all_manual,
                *sorted(add_by_source.get(source_key, ())),
                *manual_by_source.get(source_key, ()),
            ]
            removes = {*all_remove.get(None, ()), *remove_by_source.get(source_key, ())}
            changes[source_key] = (adds, removes.difference(adds))
        return changes

    def _require_all_value(self, item_source):
        """The All sources control when set, else that source's own checkbox."""
        choice = self.cleaned_data.get(ALL_SOURCES_REQUIRE_ALL_FIELD)
        if choice == REQUIRE_ALL_ON:
            return True
        if choice == REQUIRE_ALL_OFF:
            return False
        return self.cleaned_data.get(
            f"{SOURCE_REQUIRE_ALL_PREFIX}{item_source.source_id}",
            item_source.title_include_require_all,
        )

    def save(self):
        """Apply the round atomically, saving only changed sources; return how many."""
        include_changes = self._expand_pattern_changes(
            SOURCE_INCLUDE_STATE_PREFIX,
            SOURCE_INCLUDE_MANUAL_PREFIX,
            ALL_SOURCES_INCLUDE_STATE_PREFIX,
            ALL_SOURCES_INCLUDE_MANUAL_FIELD,
        )
        exclude_changes = self._expand_pattern_changes(
            SOURCE_EXCLUDE_STATE_PREFIX,
            SOURCE_EXCLUDE_MANUAL_PREFIX,
            ALL_SOURCES_EXCLUDE_STATE_PREFIX,
            ALL_SOURCES_EXCLUDE_MANUAL_FIELD,
        )

        changed_count = 0
        with transaction.atomic():
            for item_source in ItemSource.objects.select_for_update().filter(item=self.item):
                before = {
                    field: getattr(item_source, field)
                    for field in (
                        "title_include_patterns",
                        "title_exclude_patterns",
                        "title_include_require_all",
                    )
                }
                include_add, include_remove = include_changes.get(item_source.source_id, ((), ()))
                exclude_add, exclude_remove = exclude_changes.get(item_source.source_id, ((), ()))
                _apply_pattern_changes(
                    item_source,
                    include_add=include_add,
                    include_remove=include_remove,
                    exclude_add=exclude_add,
                    exclude_remove=exclude_remove,
                )
                item_source.title_include_require_all = self._require_all_value(item_source)

                changed_fields = [
                    field for field, value in before.items() if getattr(item_source, field) != value
                ]
                if changed_fields:
                    item_source.save(update_fields=changed_fields)
                    changed_count += 1
        return changed_count


def _resolve_suggestion_subsets(item_ids, pairs):
    """Map item pk -> list of ``{"value", "source"}`` entries, for a set of
    ``(source_key, value)`` pairs (either all to add, or all to remove).

    A ``source_key`` of ``None`` (a "Manual entry" row) applies to every item
    in ``item_ids`` — manual entries were never vendor-scoped. A vendor
    ``source_key`` applies only to items with that vendor's ``ItemSource``
    configured, mirroring add's existing subset semantics (design.md Decision
    5/9). Batched to one query per distinct vendor among the given pairs —
    not one query per item.
    """
    result = defaultdict(list)
    if not pairs:
        return result

    manual_values = [value for source_key, value in pairs if source_key is None]
    if manual_values:
        for item_id in item_ids:
            result[item_id].extend(
                {"value": value, "source": None} for value in manual_values
            )

    values_by_vendor = defaultdict(list)
    for source_key, value in pairs:
        if source_key is None:
            continue
        values_by_vendor[source_key].append(value)

    for source_key, values in values_by_vendor.items():
        qualifying_item_ids = ItemSource.objects.filter(
            item_id__in=item_ids, source_id=source_key
        ).values_list("item_id", flat=True)
        for item_id in qualifying_item_ids:
            result[item_id].extend(
                {"value": value, "source": source_key} for value in values
            )
    return result


def _merge_expected_entries(existing, additions):
    """Merge new ``{"value", "source"}`` entries into an item's existing
    ``expected_product_line``/``expected_category`` list.

    Deduplicates by exact ``(value, source)`` pair equality, preserving
    first-occurrence order — the same rule ``_merge_checked_and_manual``
    applies for the single-item form, so a vendor-scoped suggestion applied
    twice across bulk-edit rounds never produces a duplicate entry (design.md
    task 5.6).
    """
    seen = set()
    result = []
    for entry in (*existing, *additions):
        key = (entry["value"], entry["source"])
        if key in seen:
            continue
        seen.add(key)
        result.append({"value": entry["value"], "source": entry["source"]})
    return result


def _remove_expected_entries(existing, removals):
    """Strip ``{"value", "source"}`` entries from an item's existing
    ``expected_product_line``/``expected_category`` list.

    Filters by exact ``(value, source)`` pair inequality — sibling to
    ``_merge_expected_entries``, and just as much a no-op when ``existing``
    doesn't contain a given pair (design.md Decision 9's remove action).
    """
    if not removals:
        return existing
    remove_keys = {(entry["value"], entry["source"]) for entry in removals}
    return [
        entry
        for entry in existing
        if (entry["value"], entry["source"]) not in remove_keys
    ]


def _merge_patterns(existing, additions):
    """Add-if-absent merge of plain string search patterns.

    Simpler than ``_merge_expected_entries``: a search pattern's provenance
    is already the owning ``ItemSource`` row's own ``(item, source)`` FK, so
    no ``(value, source)``-pair dedup is needed here — plain string equality
    is enough (design.md Decision 10).
    """
    result = list(existing)
    seen = set(existing)
    for pattern in additions:
        if pattern in seen:
            continue
        seen.add(pattern)
        result.append(pattern)
    return result


def _remove_patterns(existing, removals):
    """Filter-if-present removal of plain string search patterns.

    Sibling to ``_merge_patterns``/``_remove_expected_entries``; a no-op for
    any pattern not currently present.
    """
    if not removals:
        return existing
    remove_set = set(removals)
    return [pattern for pattern in existing if pattern not in remove_set]


def _apply_pattern_changes(
    item_source, *, include_add=(), include_remove=(), exclude_add=(), exclude_remove=()
):
    """Apply add/remove sets to one ``ItemSource``'s pattern lists, without saving.

    Removes run before adds, so a pattern in both ends up present. Returns the
    names of the fields it touched.
    """
    touched_fields = []
    if include_add or include_remove:
        item_source.title_include_patterns = _merge_patterns(
            _remove_patterns(item_source.title_include_patterns, include_remove),
            include_add,
        )
        touched_fields.append("title_include_patterns")
    if exclude_add or exclude_remove:
        item_source.title_exclude_patterns = _merge_patterns(
            _remove_patterns(item_source.title_exclude_patterns, exclude_remove),
            exclude_add,
        )
        touched_fields.append("title_exclude_patterns")
    return touched_fields


def _parse_tag_states(cleaned_data):
    """Split the per-tag tri-state fields into (add ids, remove ids)."""
    add_ids, remove_ids = [], []
    for key, value in cleaned_data.items():
        if not key.startswith(TAG_STATE_PREFIX):
            continue
        pk = key[len(TAG_STATE_PREFIX):]
        if value == "add":
            add_ids.append(int(pk))
        elif value == "remove":
            remove_ids.append(int(pk))
    return add_ids, remove_ids


def _parse_expected_states(cleaned_data, prefix):
    """Split a field's per-row tri-state fields into (add pairs, remove pairs)."""
    add_pairs, remove_pairs = [], []
    for key, value in cleaned_data.items():
        if not key.startswith(prefix):
            continue
        pair = _parse_bulk_edit_suggestion_choice_value(key[len(prefix):])
        if pair is None:
            continue
        if value == "add":
            add_pairs.append(pair)
        elif value == "remove":
            remove_pairs.append(pair)
    return add_pairs, remove_pairs


def _parse_source_pattern_states(cleaned_data, prefix):
    """Split a field's per-(source, pattern) tri-state fields into
    ``{source_key: {add patterns}}`` / ``{source_key: {remove patterns}}``.
    """
    add_by_source = defaultdict(set)
    remove_by_source = defaultdict(set)
    for key, value in cleaned_data.items():
        if not key.startswith(prefix):
            continue
        pair = _parse_bulk_edit_suggestion_choice_value(key[len(prefix):])
        if pair is None:
            continue
        source_key, pattern = pair
        if value == "add":
            add_by_source[source_key].add(pattern)
        elif value == "remove":
            remove_by_source[source_key].add(pattern)
    return add_by_source, remove_by_source


def _parse_source_pattern_manual(cleaned_data, prefix):
    """Map ``source_key`` -> new pattern lines typed into that Source's
    manual-add textarea for one field (already regex-validated in
    ``BulkEditItemsForm.clean``)."""
    manual_by_source = {}
    for key, value in cleaned_data.items():
        if not key.startswith(prefix):
            continue
        source_key = key[len(prefix):]
        lines = _lines_to_list(value)
        if lines:
            manual_by_source[source_key] = lines
    return manual_by_source


def _apply_bulk_edit_to_item(
    item,
    *,
    priority,
    active,
    tags_add,
    tags_remove,
    metadata_provider_key,
    expected_product_line_add,
    expected_product_line_remove,
    expected_category_add,
    expected_category_remove,
    touched_source_keys,
    item_sources_by_key,
    include_add_by_source,
    include_remove_by_source,
    exclude_add_by_source,
    exclude_remove_by_source,
):
    update_fields = []
    if priority is not None:
        item.priority = priority
        update_fields.append("priority")
    if active is not None:
        item.active = active
        update_fields.append("active")
    if expected_product_line_add or expected_product_line_remove:
        item.expected_product_line = _merge_expected_entries(
            _remove_expected_entries(
                item.expected_product_line, expected_product_line_remove
            ),
            expected_product_line_add,
        )
        update_fields.append("expected_product_line")
    if expected_category_add or expected_category_remove:
        item.expected_category = _merge_expected_entries(
            _remove_expected_entries(
                item.expected_category, expected_category_remove
            ),
            expected_category_add,
        )
        update_fields.append("expected_category")

    provider_changed = (
        metadata_provider_key != BULK_EDIT_LEAVE
        and item.metadata_provider_key != metadata_provider_key
    )
    if provider_changed:
        item.metadata_provider_key = metadata_provider_key
        update_fields.append("metadata_provider_key")

    if update_fields:
        item.save(update_fields=update_fields)

    if tags_add:
        item.tags.add(*tags_add)
    if tags_remove:
        item.tags.remove(*tags_remove)

    for source_key in touched_source_keys:
        item_source = item_sources_by_key.get((item.pk, source_key))
        if item_source is None:
            # No ItemSource for this Source on this item — left untouched,
            # per design.md Decision 10; never create one as a side effect.
            continue
        item_source_fields = _apply_pattern_changes(
            item_source,
            include_add=include_add_by_source.get(source_key, ()),
            include_remove=include_remove_by_source.get(source_key, ()),
            exclude_add=exclude_add_by_source.get(source_key, ()),
            exclude_remove=exclude_remove_by_source.get(source_key, ()),
        )
        if item_source_fields:
            item_source.save(update_fields=item_source_fields)

    if provider_changed:
        sync_metadata_after_save(item, provider_changed=True, text_changed=False)


def apply_bulk_edit(item_ids, cleaned_data):
    """Best-effort per-item apply of one bulk-edit round.

    Every item in ``item_ids`` is attempted independently; one item's failure
    does not stop the rest from being attempted (design.md Decision 7).
    Returns a list of ``{"item", "success", "error"}`` dicts in ``item_ids``
    order, omitting any id that no longer resolves to an existing item.
    """
    product_line_add_pairs, product_line_remove_pairs = _parse_expected_states(
        cleaned_data, EXPECTED_PRODUCT_LINE_STATE_PREFIX
    )
    category_add_pairs, category_remove_pairs = _parse_expected_states(
        cleaned_data, EXPECTED_CATEGORY_STATE_PREFIX
    )
    product_line_adds = _resolve_suggestion_subsets(item_ids, product_line_add_pairs)
    product_line_removes = _resolve_suggestion_subsets(
        item_ids, product_line_remove_pairs
    )
    category_adds = _resolve_suggestion_subsets(item_ids, category_add_pairs)
    category_removes = _resolve_suggestion_subsets(item_ids, category_remove_pairs)

    tag_add_ids, tag_remove_ids = _parse_tag_states(cleaned_data)
    tags_by_pk = {
        tag.pk: tag
        for tag in Tag.objects.filter(pk__in={*tag_add_ids, *tag_remove_ids})
    }
    tags_add = [tags_by_pk[pk] for pk in tag_add_ids if pk in tags_by_pk]
    tags_remove = [tags_by_pk[pk] for pk in tag_remove_ids if pk in tags_by_pk]

    metadata_provider_key = cleaned_data.get("metadata_provider_key", BULK_EDIT_LEAVE)
    priority = cleaned_data.get("priority")
    active = cleaned_data.get("active")

    include_add_by_source, include_remove_by_source = _parse_source_pattern_states(
        cleaned_data, SOURCE_INCLUDE_STATE_PREFIX
    )
    exclude_add_by_source, exclude_remove_by_source = _parse_source_pattern_states(
        cleaned_data, SOURCE_EXCLUDE_STATE_PREFIX
    )
    # Manual-add textarea lines join the same add-set as "add"-state
    # tri-state rows — one apply pathway, not two (design.md Decision 10).
    for source_key, lines in _parse_source_pattern_manual(
        cleaned_data, SOURCE_INCLUDE_MANUAL_PREFIX
    ).items():
        include_add_by_source[source_key] |= set(lines)
    for source_key, lines in _parse_source_pattern_manual(
        cleaned_data, SOURCE_EXCLUDE_MANUAL_PREFIX
    ).items():
        exclude_add_by_source[source_key] |= set(lines)

    touched_source_keys = (
        set(include_add_by_source)
        | set(include_remove_by_source)
        | set(exclude_add_by_source)
        | set(exclude_remove_by_source)
    )
    item_sources_by_key = {}
    if touched_source_keys:
        item_sources_by_key = {
            (item_source.item_id, item_source.source_id): item_source
            for item_source in ItemSource.objects.filter(
                item_id__in=item_ids, source_id__in=touched_source_keys
            )
        }

    items_by_pk = {
        item.pk: item
        for item in SearchableItem.objects.filter(pk__in=item_ids).prefetch_related("tags")
    }

    results = []
    for pk in item_ids:
        item = items_by_pk.get(pk)
        if item is None:
            continue
        if is_protected(item):
            results.append({
                "item": item,
                "success": False,
                "skipped": True,
                "error": "Skipped: protected demo item",
            })
            continue
        try:
            with transaction.atomic():
                _apply_bulk_edit_to_item(
                    item,
                    priority=priority,
                    active=active,
                    tags_add=tags_add,
                    tags_remove=tags_remove,
                    metadata_provider_key=metadata_provider_key,
                    expected_product_line_add=product_line_adds.get(pk, []),
                    expected_product_line_remove=product_line_removes.get(pk, []),
                    expected_category_add=category_adds.get(pk, []),
                    expected_category_remove=category_removes.get(pk, []),
                    touched_source_keys=touched_source_keys,
                    item_sources_by_key=item_sources_by_key,
                    include_add_by_source=include_add_by_source,
                    include_remove_by_source=include_remove_by_source,
                    exclude_add_by_source=exclude_add_by_source,
                    exclude_remove_by_source=exclude_remove_by_source,
                )
            results.append({"item": item, "success": True, "error": ""})
        except Exception as exc:
            results.append({"item": item, "success": False, "error": str(exc)})
    return results
