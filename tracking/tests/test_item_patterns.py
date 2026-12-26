"""item-source-pattern-editing: the single-item patterns page and its form."""

import re
from unittest.mock import patch
from urllib.parse import urlencode

from django.conf import settings
from django.contrib.messages import get_messages
from django.db import DatabaseError, connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from tracking.forms import (
    ALL_SOURCES_EXCLUDE_MANUAL_FIELD,
    ALL_SOURCES_EXCLUDE_STATE_PREFIX,
    ALL_SOURCES_INCLUDE_MANUAL_FIELD,
    ALL_SOURCES_INCLUDE_STATE_PREFIX,
    ALL_SOURCES_REQUIRE_ALL_FIELD,
    BULK_EDIT_LEAVE,
    REQUIRE_ALL_OFF,
    REQUIRE_ALL_ON,
    SOURCE_EXCLUDE_MANUAL_PREFIX,
    SOURCE_EXCLUDE_STATE_PREFIX,
    SOURCE_INCLUDE_MANUAL_PREFIX,
    SOURCE_INCLUDE_STATE_PREFIX,
    SOURCE_REQUIRE_ALL_PREFIX,
    ItemPatternsForm,
    _bulk_edit_suggestion_choice_value,
    apply_bulk_edit,
)
from tracking.demo import dataset
from tracking.demo.protection import PROTECTED_MESSAGE
from tracking.models import ItemSource, Source, WebUpdate
from tracking.tests.base import AuthedClientTestCase
from tracking.tests.demo_base import SEED_ITEM_PKS, DemoTestCase
from tracking.tests.factories import make_item, make_item_source, make_search_result, make_source

REGEX_HELP_BUTTON = 'aria-label="Regular expression help"'


def _state_key(prefix, source_key, pattern):
    return prefix + _bulk_edit_suggestion_choice_value(source_key, pattern)


def _include_row(source_key, pattern):
    return _state_key(SOURCE_INCLUDE_STATE_PREFIX, source_key, pattern)


def _exclude_row(source_key, pattern):
    return _state_key(SOURCE_EXCLUDE_STATE_PREFIX, source_key, pattern)


def _all_include_row(pattern):
    return _state_key(ALL_SOURCES_INCLUDE_STATE_PREFIX, None, pattern)


def _all_exclude_row(pattern):
    return _state_key(ALL_SOURCES_EXCLUDE_STATE_PREFIX, None, pattern)


def _require_all_checkbox(source_key):
    return f"{SOURCE_REQUIRE_ALL_PREFIX}{source_key}"


def _untouched_checkboxes(item):
    """POST fragment a browser sends for checkboxes the operator left alone."""
    return {
        _require_all_checkbox(item_source.source_id): "on"
        for item_source in ItemSource.objects.filter(item=item)
        if item_source.title_include_require_all
    }


class PatternsItemMixin:
    """An item linked to sources ``aaa``, ``bbb`` and ``ccc``."""

    source_keys = ("aaa", "bbb", "ccc")

    def _make_item(self, keys=None, text="", **links):
        item = make_item(text=text)
        for key in keys if keys is not None else self.source_keys:
            source = make_source(key=key, name=f"Source {key}", parser_key="cc")
            make_item_source(item, source, **links.get(key, {}))
        return item

    def _item_source(self, item, key):
        return ItemSource.objects.get(item=item, source_id=key)

    def _patterns(self, item, key):
        item_source = self._item_source(item, key)
        return item_source.title_include_patterns, item_source.title_exclude_patterns

    def _form(self, item, extra=None):
        return ItemPatternsForm({**_untouched_checkboxes(item), **(extra or {})}, item=item)

    def _apply(self, item, extra=None):
        form = self._form(item, extra)
        self.assertTrue(form.is_valid(), form.errors)
        return form.save()


class ItemPatternsFormFieldTests(PatternsItemMixin, TestCase):
    def test_new_rows_default_to_require_all_off(self):
        item = self._make_item(["aaa"])
        self.assertFalse(self._item_source(item, "aaa").title_include_require_all)

    def test_only_linked_sources_get_a_group(self):
        item = self._make_item(["aaa", "bbb"])
        make_source(key="zzz", name="Unlinked", parser_key="cc")

        form = ItemPatternsForm(item=item)

        self.assertEqual(
            [group["source"].key for group in form.source_pattern_groups], ["aaa", "bbb"]
        )
        self.assertFalse(any("zzz" in name for name in form.fields))

    def test_rows_and_boxes_come_from_each_sources_own_lists(self):
        item = self._make_item(
            ["aaa", "bbb"],
            aaa={"title_include_patterns": ["5070"]},
            bbb={"title_exclude_patterns": ["Used"]},
        )

        groups = {g["source"].key: g for g in ItemPatternsForm(item=item).source_pattern_groups}

        self.assertEqual([row["value"] for row in groups["aaa"]["include_rows"]], ["5070"])
        self.assertEqual(groups["aaa"]["exclude_rows"], [])
        self.assertEqual([row["value"] for row in groups["bbb"]["exclude_rows"]], ["Used"])
        for group in groups.values():
            self.assertIsNotNone(group["include_manual_field"])
            self.assertIsNotNone(group["exclude_manual_field"])
            for row in group["include_rows"] + group["exclude_rows"]:
                self.assertEqual(row["selected"], BULK_EDIT_LEAVE)
                self.assertEqual(row["annotation"], "")

    def test_no_item_level_or_url_fields(self):
        item = self._make_item(["aaa", "bbb"])
        names = set(ItemPatternsForm(item=item).fields)
        for name in (
            "url_suffix",
            "pinned_url",
            "priority",
            "active",
            "metadata_provider_key",
            "tags",
            "expected_product_line",
            "expected_category",
        ):
            self.assertNotIn(name, names)
        self.assertFalse(any(name.startswith(("tag_state", "expected_")) for name in names))

    def test_checkboxes_reflect_stored_values(self):
        item = self._make_item(["aaa", "bbb"], aaa={"title_include_require_all": True})

        groups = {g["source"].key: g for g in ItemPatternsForm(item=item).source_pattern_groups}

        self.assertTrue(groups["aaa"]["require_all_field"].value())
        self.assertFalse(groups["bbb"]["require_all_field"].value())


class AllSourcesGroupFieldTests(PatternsItemMixin, TestCase):
    def test_one_source_has_no_group(self):
        form = ItemPatternsForm(item=self._make_item(["aaa"]))
        self.assertIsNone(form.all_sources_group)
        self.assertNotIn(ALL_SOURCES_REQUIRE_ALL_FIELD, form.fields)
        self.assertNotIn(ALL_SOURCES_INCLUDE_MANUAL_FIELD, form.fields)

    def test_two_sources_have_the_group(self):
        form = ItemPatternsForm(item=self._make_item(["aaa", "bbb"]))
        self.assertIsNotNone(form.all_sources_group)
        self.assertIn(ALL_SOURCES_REQUIRE_ALL_FIELD, form.fields)
        self.assertIn(ALL_SOURCES_INCLUDE_MANUAL_FIELD, form.fields)
        self.assertIn(ALL_SOURCES_EXCLUDE_MANUAL_FIELD, form.fields)

    def test_union_rows_show_how_many_sources_have_each_pattern(self):
        item = self._make_item(
            aaa={"title_exclude_patterns": ["Used", "Refurb"]},
            bbb={"title_exclude_patterns": ["Used"]},
            ccc={"title_include_patterns": ["5070"]},
        )

        group = ItemPatternsForm(item=item).all_sources_group

        self.assertEqual(
            [(row["value"], row["annotation"]) for row in group["exclude_rows"]],
            [("Used", "On 2 / 3 sources"), ("Refurb", "On 1 / 3 sources")],
        )
        self.assertEqual(
            [(row["value"], row["annotation"]) for row in group["include_rows"]],
            [("5070", "On 1 / 3 sources")],
        )
        self.assertEqual(group["require_all_field"].value(), BULK_EDIT_LEAVE)


class AllSourcesExpansionTests(PatternsItemMixin, TestCase):
    def test_box_adds_to_every_source(self):
        item = self._make_item(bbb={"title_include_patterns": ["5070"]})

        self._apply(item, {ALL_SOURCES_INCLUDE_MANUAL_FIELD: r"\b137\b"})

        self.assertEqual(self._patterns(item, "aaa")[0], [r"\b137\b"])
        self.assertEqual(self._patterns(item, "bbb")[0], ["5070", r"\b137\b"])
        self.assertEqual(self._patterns(item, "ccc")[0], [r"\b137\b"])

    def test_row_add_reaches_only_sources_lacking_it(self):
        item = self._make_item(aaa={"title_exclude_patterns": ["Used", "Refurb"]})

        self._apply(item, {_all_exclude_row("Used"): "add"})

        self.assertEqual(self._patterns(item, "aaa")[1], ["Used", "Refurb"])
        self.assertEqual(self._patterns(item, "bbb")[1], ["Used"])
        self.assertEqual(self._patterns(item, "ccc")[1], ["Used"])

    def test_row_remove_clears_every_source_and_keeps_other_patterns(self):
        item = self._make_item(
            aaa={"title_exclude_patterns": ["Used", "Refurb"]},
            bbb={"title_exclude_patterns": ["Used"]},
            ccc={"title_exclude_patterns": ["Foil"]},
        )

        self._apply(item, {_all_exclude_row("Used"): "remove"})

        self.assertEqual(self._patterns(item, "aaa")[1], ["Refurb"])
        self.assertEqual(self._patterns(item, "bbb")[1], [])
        self.assertEqual(self._patterns(item, "ccc")[1], ["Foil"])

    def test_per_source_add_beats_all_sources_remove(self):
        item = self._make_item(
            aaa={"title_include_patterns": ["5070", "OC"]},
            bbb={"title_include_patterns": ["5070"]},
            ccc={"title_include_patterns": ["5070"]},
        )

        self._apply(
            item,
            {_all_include_row("5070"): "remove", _include_row("aaa", "5070"): "add"},
        )

        # Its position is kept too: nothing about this source really changed.
        self.assertEqual(self._patterns(item, "aaa")[0], ["5070", "OC"])
        self.assertEqual(self._patterns(item, "bbb")[0], [])
        self.assertEqual(self._patterns(item, "ccc")[0], [])

    def test_all_sources_add_beats_per_source_remove(self):
        item = self._make_item(["aaa", "bbb"], aaa={"title_include_patterns": ["5070"]})

        self._apply(
            item,
            {_all_include_row("5070"): "add", _include_row("aaa", "5070"): "remove"},
        )

        self.assertEqual(self._patterns(item, "aaa")[0], ["5070"])
        self.assertEqual(self._patterns(item, "bbb")[0], ["5070"])

    def test_no_item_source_is_created(self):
        item = self._make_item(["aaa", "bbb"])
        make_source(key="zzz", name="Unlinked", parser_key="cc")

        self._apply(
            item,
            {
                ALL_SOURCES_INCLUDE_MANUAL_FIELD: "5070",
                _require_all_checkbox("zzz"): "on",
                f"{SOURCE_INCLUDE_MANUAL_PREFIX}zzz": "Used",
            },
        )

        self.assertEqual(ItemSource.objects.filter(item=item).count(), 2)
        self.assertFalse(ItemSource.objects.filter(source_id="zzz").exists())


class RequireAllControlTests(PatternsItemMixin, TestCase):
    def _settings(self, item):
        return {
            item_source.source_id: item_source.title_include_require_all
            for item_source in ItemSource.objects.filter(item=item)
        }

    def test_leave_unchanged_respects_each_checkbox(self):
        item = self._make_item(["aaa", "bbb"])

        self._apply(
            item,
            {ALL_SOURCES_REQUIRE_ALL_FIELD: BULK_EDIT_LEAVE, _require_all_checkbox("aaa"): "on"},
        )

        self.assertEqual(self._settings(item), {"aaa": True, "bbb": False})

    def test_require_all_overrides_unticked_checkboxes(self):
        item = self._make_item(["aaa", "bbb"])

        self._apply(
            item,
            {ALL_SOURCES_REQUIRE_ALL_FIELD: REQUIRE_ALL_ON, _require_all_checkbox("aaa"): "on"},
        )

        self.assertEqual(self._settings(item), {"aaa": True, "bbb": True})

    def test_match_any_overrides_ticked_checkboxes(self):
        item = self._make_item(["aaa", "bbb"], aaa={"title_include_require_all": True})

        self._apply(item, {ALL_SOURCES_REQUIRE_ALL_FIELD: REQUIRE_ALL_OFF})

        self.assertEqual(self._settings(item), {"aaa": False, "bbb": False})

    def test_unticking_a_checkbox_turns_the_setting_off(self):
        item = self._make_item(["aaa"], aaa={"title_include_require_all": True})

        form = ItemPatternsForm({}, item=item)
        self.assertTrue(form.is_valid(), form.errors)
        form.save()

        self.assertEqual(self._settings(item), {"aaa": False})

    def test_enabling_leaves_stored_patterns_unchanged(self):
        item = self._make_item(["aaa"], aaa={"title_include_patterns": ["5070", r"16\s?GB"]})

        self._apply(item, {_require_all_checkbox("aaa"): "on"})

        self.assertEqual(self._patterns(item, "aaa")[0], ["5070", r"16\s?GB"])


class AtomicApplyTests(PatternsItemMixin, AuthedClientTestCase):
    def test_one_invalid_line_changes_nothing_and_keeps_entries(self):
        item = self._make_item(["aaa", "bbb"])
        bad_field = f"{SOURCE_EXCLUDE_MANUAL_PREFIX}bbb"

        response = self.client.post(
            reverse("item_patterns", args=[item.pk]),
            {
                f"{SOURCE_INCLUDE_MANUAL_PREFIX}aaa": "5070",
                bad_field: "(unclosed",
                _require_all_checkbox("aaa"): "on",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(self._patterns(item, "aaa"), ([], []))
        self.assertEqual(self._patterns(item, "bbb"), ([], []))
        self.assertFalse(self._item_source(item, "aaa").title_include_require_all)

        form = response.context["form"]
        self.assertEqual(list(form.errors), [bad_field])
        self.assertContains(response, "Invalid regex pattern")
        self.assertContains(response, "Nothing was saved")
        self.assertContains(response, ">\n5070</textarea>")
        self.assertContains(response, ">\n(unclosed</textarea>")

    def test_invalid_all_sources_line_is_reported_on_its_own_box(self):
        item = self._make_item(["aaa", "bbb"])

        response = self.client.post(
            reverse("item_patterns", args=[item.pk]),
            {ALL_SOURCES_INCLUDE_MANUAL_FIELD: "(unclosed"},
        )

        self.assertEqual(list(response.context["form"].errors), [ALL_SOURCES_INCLUDE_MANUAL_FIELD])
        self.assertEqual(self._patterns(item, "aaa"), ([], []))

    def test_rejected_round_keeps_row_selections(self):
        item = self._make_item(["aaa", "bbb"], aaa={"title_include_patterns": ["5070"]})
        row_key = _include_row("aaa", "5070")

        response = self.client.post(
            reverse("item_patterns", args=[item.pk]),
            {row_key: "remove", f"{SOURCE_INCLUDE_MANUAL_PREFIX}bbb": "(unclosed"},
        )

        group = response.context["form"].source_pattern_groups[0]
        self.assertEqual(group["include_rows"][0]["selected"], "remove")

    def test_save_failure_rolls_back_every_source(self):
        item = self._make_item(["aaa", "bbb"])
        original_save = ItemSource.save
        calls = []

        def fail_on_second_save(instance, *args, **kwargs):
            calls.append(instance.pk)
            if len(calls) == 2:
                raise DatabaseError("simulated failure")
            return original_save(instance, *args, **kwargs)

        with patch.object(ItemSource, "save", fail_on_second_save):
            with self.assertLogs("tracking.views", "ERROR"):
                response = self.client.post(
                    reverse("item_patterns", args=[item.pk]),
                    {ALL_SOURCES_INCLUDE_MANUAL_FIELD: "5070", _require_all_checkbox("aaa"): "on"},
                )

        self.assertEqual(len(calls), 2)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self._patterns(item, "aaa"), ([], []))
        self.assertEqual(self._patterns(item, "bbb"), ([], []))
        self.assertFalse(self._item_source(item, "aaa").title_include_require_all)
        self.assertContains(response, "Nothing was saved")
        self.assertContains(response, ">\n5070</textarea>")
        self.assertEqual(self._form_group_patterns(response), [[], []])

    @staticmethod
    def _form_group_patterns(response):
        return [
            group["item_source"].title_include_patterns
            for group in response.context["form"].source_pattern_groups
        ]


class IdempotentApplyTests(PatternsItemMixin, TestCase):
    def test_lines_stored_as_typed_and_as_separate_entries(self):
        item = self._make_item(["aaa"])

        self._apply(item, {f"{SOURCE_INCLUDE_MANUAL_PREFIX}aaa": "5070\n16\\s?GB\n\n  Founders  "})

        self.assertEqual(self._patterns(item, "aaa")[0], ["5070", r"16\s?GB", "Founders"])

    def test_different_patterns_for_each_source(self):
        item = self._make_item(["aaa", "bbb"])

        self._apply(
            item,
            {
                f"{SOURCE_INCLUDE_MANUAL_PREFIX}aaa": "5070",
                f"{SOURCE_EXCLUDE_MANUAL_PREFIX}bbb": "Used",
            },
        )

        self.assertEqual(self._patterns(item, "aaa"), (["5070"], []))
        self.assertEqual(self._patterns(item, "bbb"), ([], ["Used"]))

    def test_adding_a_pattern_already_present_has_no_effect(self):
        item = self._make_item(["aaa", "bbb"], aaa={"title_include_patterns": ["5070", "OC"]})

        changed = self._apply(
            item,
            {
                f"{SOURCE_INCLUDE_MANUAL_PREFIX}aaa": "5070\n5070",
                _include_row("aaa", "OC"): "add",
            },
        )

        self.assertEqual(changed, 0)
        self.assertEqual(self._patterns(item, "aaa")[0], ["5070", "OC"])

    def test_duplicate_lines_store_once(self):
        item = self._make_item(["aaa", "bbb"])

        self._apply(
            item,
            {
                ALL_SOURCES_INCLUDE_MANUAL_FIELD: "5070\n5070",
                f"{SOURCE_INCLUDE_MANUAL_PREFIX}aaa": "5070",
            },
        )

        self.assertEqual(self._patterns(item, "aaa")[0], ["5070"])
        self.assertEqual(self._patterns(item, "bbb")[0], ["5070"])

    def test_removing_a_pattern_keeps_the_others(self):
        item = self._make_item(["aaa"], aaa={"title_include_patterns": ["5070", r"16\s?GB"]})

        self._apply(item, {_include_row("aaa", r"16\s?GB"): "remove"})

        self.assertEqual(self._patterns(item, "aaa")[0], ["5070"])

    def test_removing_a_pattern_on_only_one_source_is_harmless(self):
        item = self._make_item(["aaa", "bbb"], aaa={"title_exclude_patterns": ["Used"]})

        self._apply(item, {_all_exclude_row("Used"): "remove"})

        self.assertEqual(self._patterns(item, "aaa")[1], [])
        self.assertEqual(self._patterns(item, "bbb")[1], [])

    def test_only_changed_sources_are_saved(self):
        item = self._make_item(["aaa", "bbb"])

        with patch.object(ItemSource, "save", autospec=True) as save:
            changed = self._apply(item, {f"{SOURCE_INCLUDE_MANUAL_PREFIX}aaa": "5070"})

        self.assertEqual(changed, 1)
        self.assertEqual(save.call_count, 1)
        self.assertEqual(save.call_args.kwargs["update_fields"], ["title_include_patterns"])


class BulkEditLeavesRequireAllAloneTests(PatternsItemMixin, TestCase):
    def test_bulk_edit_add_keeps_setting_and_new_pattern_is_required(self):
        from tracking.matching import result_matches_item_source

        item = self._make_item(
            ["aaa"],
            aaa={"title_include_patterns": ["5070"], "title_include_require_all": True},
        )

        results = apply_bulk_edit(
            [item.pk], {f"{SOURCE_INCLUDE_MANUAL_PREFIX}aaa": "16GB", "metadata_provider_key": BULK_EDIT_LEAVE}
        )
        self.assertTrue(results[0]["success"])

        item_source = self._item_source(item, "aaa")
        self.assertTrue(item_source.title_include_require_all)
        self.assertEqual(item_source.title_include_patterns, ["5070", "16GB"])
        self.assertFalse(result_matches_item_source("RTX 5070 8GB", "", "", item_source))
        self.assertTrue(result_matches_item_source("RTX 5070 16GB", "", "", item_source))


class ItemPatternsViewTests(PatternsItemMixin, AuthedClientTestCase):
    def _url(self, item):
        return reverse("item_patterns", args=[item.pk])

    def _messages(self, response):
        return [str(message) for message in get_messages(response.wsgi_request)]

    def test_apply_redirects_to_itself_with_confirmation(self):
        item = self._make_item(["aaa", "bbb"])

        response = self.client.post(self._url(item), {ALL_SOURCES_INCLUDE_MANUAL_FIELD: "5070"})

        self.assertRedirects(response, self._url(item))
        self.assertEqual(self._messages(response), ["Patterns updated on 2 sources."])

    def test_after_apply_page_shows_saved_patterns_with_controls_reset(self):
        item = self._make_item(["aaa", "bbb"])

        response = self.client.post(
            self._url(item), {ALL_SOURCES_INCLUDE_MANUAL_FIELD: "5070"}, follow=True
        )

        form = response.context["form"]
        self.assertFalse(form.is_bound)
        self.assertEqual(form["all_sources_include_manual"].value(), None)
        self.assertEqual(form.all_sources_group["include_rows"][0]["value"], "5070")
        self.assertEqual(form.all_sources_group["include_rows"][0]["selected"], BULK_EDIT_LEAVE)
        self.assertContains(response, "Patterns updated on 2 sources.")

    def test_no_change_submission_gets_a_neutral_message(self):
        item = self._make_item(["aaa"])

        response = self.client.post(self._url(item), {}, follow=True)

        self.assertRedirects(response, self._url(item))
        self.assertContains(response, "No changes to apply.")
        self.assertContains(response, "alert-info")
        self.assertNotContains(response, "Patterns updated")

    def test_repeated_get_changes_nothing(self):
        item = self._make_item(["aaa"], aaa={"title_include_patterns": ["5070"]})
        self.client.post(self._url(item), {_require_all_checkbox("aaa"): "on"})
        expected = self._item_source(item, "aaa")

        for _ in range(2):
            self.assertEqual(self.client.get(self._url(item)).status_code, 200)

        item_source = self._item_source(item, "aaa")
        self.assertEqual(item_source.title_include_patterns, expected.title_include_patterns)
        self.assertTrue(item_source.title_include_require_all)

    def test_done_returns_to_sources_page(self):
        item = self._make_item(["aaa"])
        sources_url = reverse("item_sources", args=[item.pk])

        response = self.client.get(self._url(item))

        self.assertContains(response, f'<a href="{sources_url}" class="btn btn-outline-secondary">Done</a>')

    def test_unknown_item_is_not_found(self):
        self.assertEqual(self.client.get(reverse("item_patterns", args=[999999])).status_code, 404)

    def test_login_is_required(self):
        item = self._make_item(["aaa"])
        self.client.logout()
        self.assertEqual(self.client.get(self._url(item)).status_code, 302)

    def test_item_without_sources_still_renders(self):
        item = self._make_item([])
        response = self.client.get(self._url(item))
        self.assertContains(response, "No sources linked yet.")
        self.assertNotContains(response, 'type="submit" class="btn btn-primary"')


class MatchFeedbackTests(PatternsItemMixin, AuthedClientTestCase):
    def _store(self, item, key, *titles, **extra):
        update = WebUpdate.objects.create()
        for title in titles:
            make_search_result(item, Source.objects.get(pk=key), update, title=title, **extra)

    def _page(self, item):
        return self.client.get(reverse("item_patterns", args=[item.pk]))

    def _feedback(self, response):
        return {
            group["source"].key: group["feedback"]
            for group in response.context["form"].source_pattern_groups
        }

    def test_partial_count(self):
        item = self._make_item(["aaa"], aaa={"title_include_patterns": ["5070"]})
        self._store(item, "aaa", "RTX 5070", "RTX 5070 OC", "RTX 4060")

        response = self._page(item)

        self.assertEqual(self._feedback(response)["aaa"], {"matching": 2, "total": 3})
        self.assertContains(response, "2 of 3 stored titles match")
        self.assertNotContains(response, "may contribute no price")

    def test_each_source_is_counted_separately(self):
        item = self._make_item(["aaa", "bbb"], aaa={"title_include_patterns": ["5070"]})
        self._store(item, "aaa", "RTX 5070", "RTX 4060")
        self._store(item, "bbb", "RTX 4060")

        feedback = self._feedback(self._page(item))

        self.assertEqual(feedback["aaa"], {"matching": 1, "total": 2})
        self.assertEqual(feedback["bbb"], {"matching": 1, "total": 1})

    def test_repeat_stored_rows_count_as_one_title(self):
        item = self._make_item(["aaa"])
        self._store(item, "aaa", "RTX 5070", "RTX 5070")
        self.assertEqual(self._feedback(self._page(item))["aaa"], {"matching": 1, "total": 1})

    def test_zero_matches_warns(self):
        item = self._make_item(["aaa"], aaa={"title_include_patterns": ["5090"]})
        self._store(item, "aaa", "RTX 5070", "RTX 4060")

        response = self._page(item)

        self.assertContains(response, "0 of 2 stored titles match")
        self.assertContains(response, "may contribute no price")

    def test_no_stored_results_is_stated_without_warning(self):
        item = self._make_item(["aaa"], aaa={"title_include_patterns": ["5090"]})

        response = self._page(item)

        self.assertContains(response, "No stored results yet")
        self.assertNotContains(response, "stored titles match")
        self.assertNotContains(response, "may contribute no price")

    def test_title_failing_only_the_search_term_does_not_count(self):
        item = self._make_item(["aaa"], text="Lightning Bolt", aaa={"title_include_patterns": ["NM"]})
        self._store(item, "aaa", "Lightning Bolt (NM)", "Chain Lightning (NM)")

        self.assertEqual(self._feedback(self._page(item))["aaa"], {"matching": 1, "total": 2})

    def test_title_counts_when_any_stored_combination_passes(self):
        item = self._make_item(["aaa"])
        item.expected_category = [{"value": "Cards", "source": None}]
        item.save(update_fields=["expected_category"])
        self._store(item, "aaa", "RTX 5070", category="Toys")
        self._store(item, "aaa", "RTX 5070", category="Cards")
        self._store(item, "aaa", "RTX 4060", category="Toys")

        self.assertEqual(self._feedback(self._page(item))["aaa"], {"matching": 1, "total": 2})

    def test_require_all_is_reflected(self):
        item = self._make_item(
            ["aaa"],
            aaa={"title_include_patterns": ["5070", "16GB"], "title_include_require_all": True},
        )
        self._store(item, "aaa", "RTX 5070 16GB", "RTX 5070 8GB", "RTX 4060 16GB")

        self.assertEqual(self._feedback(self._page(item))["aaa"], {"matching": 1, "total": 3})

    def test_feedback_updates_after_applying(self):
        item = self._make_item(["aaa"])
        self._store(item, "aaa", "RTX 5070", "RTX 4060", "RX 7900")

        response = self.client.post(
            reverse("item_patterns", args=[item.pk]),
            {f"{SOURCE_INCLUDE_MANUAL_PREFIX}aaa": "5070"},
            follow=True,
        )

        self.assertContains(response, "1 of 3 stored titles match")

    def test_rejected_submission_counts_saved_patterns_only(self):
        item = self._make_item(["aaa", "bbb"])
        self._store(item, "aaa", "RTX 5070", "RTX 4060")

        response = self.client.post(
            reverse("item_patterns", args=[item.pk]),
            {
                f"{SOURCE_INCLUDE_MANUAL_PREFIX}aaa": "5070",
                f"{SOURCE_EXCLUDE_MANUAL_PREFIX}bbb": "(unclosed",
            },
        )

        self.assertEqual(self._feedback(response)["aaa"], {"matching": 2, "total": 2})
        self.assertContains(response, "2 of 2 stored titles match")

    def test_query_count_stays_constant_as_sources_are_added(self):
        def count_queries(keys):
            item = self._make_item(keys)
            for key in keys:
                self._store(item, key, "RTX 5070", "RTX 4060", category=None, product_line=None)
            url = reverse("item_patterns", args=[item.pk])
            with CaptureQueriesContext(connection) as queries:
                self.assertEqual(self.client.get(url).status_code, 200)
            return len(queries)

        self.assertEqual(count_queries(["q1", "q2"]), count_queries(["r1", "r2", "r3", "r4", "r5"]))


class ItemPatternsRenderTests(PatternsItemMixin, AuthedClientTestCase):
    def test_page_has_every_element(self):
        item = self._make_item(
            ["aaa", "bbb"],
            text="RTX",
            aaa={"title_include_patterns": ["5070"], "title_include_require_all": True},
            bbb={"title_exclude_patterns": ["Used"]},
        )

        response = self.client.get(reverse("item_patterns", args=[item.pk]))

        self.assertContains(response, "All sources")
        self.assertContains(response, "Source aaa")
        self.assertContains(response, "Source bbb")
        self.assertContains(response, "On 1 / 2 sources", count=2)
        self.assertContains(response, 'name="all_sources_include_manual"')
        self.assertContains(response, 'name="all_sources_exclude_manual"')
        self.assertContains(response, 'name="source_include_manual:aaa"')
        self.assertContains(response, 'name="source_exclude_manual:bbb"')
        self.assertContains(response, 'name="all_sources_require_all"')
        self.assertContains(response, "No patterns defined.")
        self.assertContains(response, "No stored results yet", count=2)
        self.assertContains(response, ">Apply</button>")
        self.assertContains(response, ">Done</a>")
        self.assertNotContains(response, "Active on")

    def test_either_or_reminder_is_beside_each_control(self):
        item = self._make_item(["aaa", "bbb"])

        response = self.client.get(reverse("item_patterns", args=[item.pk]))

        # The All sources control, plus one checkbox per source.
        self.assertContains(response, "Foil|Etched.", count=3)
        self.assertContains(response, "Every Include pattern must match", count=3)

    def test_checkbox_ticked_only_for_the_stored_source(self):
        item = self._make_item(["aaa", "bbb"], aaa={"title_include_require_all": True})

        response = self.client.get(reverse("item_patterns", args=[item.pk]))

        content = response.content.decode()
        ticked = re.search(r'<input[^>]*name="source_require_all:aaa"[^>]*>', content).group()
        unticked = re.search(r'<input[^>]*name="source_require_all:bbb"[^>]*>', content).group()
        self.assertIn(" checked", ticked)
        self.assertNotIn(" checked", unticked)
        # The help text is the element the input says describes it.
        self.assertIn('aria-describedby="id_source_require_all:aaa_helptext"', ticked)
        self.assertContains(response, 'id="id_source_require_all:aaa_helptext"')

    def test_one_source_page_has_no_all_sources_group(self):
        item = self._make_item(["aaa"])
        response = self.client.get(reverse("item_patterns", args=[item.pk]))
        self.assertNotContains(response, "All sources")
        self.assertNotContains(response, "all_sources_")


class SourcesPageIntegrationTests(PatternsItemMixin, AuthedClientTestCase):
    def test_link_shown_with_sources(self):
        item = self._make_item(["aaa"])
        response = self.client.get(reverse("item_sources", args=[item.pk]))
        self.assertContains(response, reverse("item_patterns", args=[item.pk]))
        self.assertContains(response, "Edit Patterns")

    def test_link_hidden_without_sources(self):
        item = self._make_item([])
        response = self.client.get(reverse("item_sources", args=[item.pk]))
        self.assertNotContains(response, "Edit Patterns")
        self.assertContains(response, "No sources linked yet.")

    def test_column_shows_all_or_any(self):
        item = self._make_item(["aaa", "bbb"], aaa={"title_include_require_all": True})

        response = self.client.get(reverse("item_sources", args=[item.pk]))

        self.assertContains(response, "<td>All</td>", count=1, html=True)
        self.assertContains(response, "<td>Any</td>", count=1, html=True)


class RegexHelpRenderTests(PatternsItemMixin, AuthedClientTestCase):
    def _assert_help(self, response):
        self.assertContains(response, REGEX_HELP_BUTTON, count=1)
        self.assertContains(response, 'data-bs-trigger="hover focus"')
        self.assertContains(response, "case-insensitive")
        for example in (r"16\s?GB", r"\b137\b", "Foil|Etched", "MSI.*5070", r"\(NM\)"):
            self.assertContains(response, example)

    def test_patterns_page(self):
        item = self._make_item(["aaa"])
        self._assert_help(self.client.get(reverse("item_patterns", args=[item.pk])))

    def test_single_source_add_form(self):
        item = self._make_item([])
        self._assert_help(self.client.get(reverse("add_item_source", args=[item.pk])))

    def test_single_source_edit_form(self):
        item = self._make_item(["aaa"])
        item_source = self._item_source(item, "aaa")
        self._assert_help(self.client.get(reverse("edit_item_source", args=[item_source.pk])))

    def test_bulk_add(self):
        self._assert_help(self.client.get(reverse("bulk_add")))

    def test_bulk_edit(self):
        item = self._make_item(["aaa"])
        self._assert_help(self.client.post(reverse("bulk_edit_items"), {"item_ids": [item.pk]}))

    def test_base_initialises_popovers_once(self):
        response = self.client.get(reverse("view_terms"))
        self.assertContains(response, "bootstrap.Popover.getOrCreateInstance", count=1)
        self.assertNotContains(response, REGEX_HELP_BUTTON)


class DemoItemPatternsTests(DemoTestCase):
    def _url(self, item):
        return reverse("item_patterns", args=[item.pk])

    def _item_source(self, item, key):
        return ItemSource.objects.get(item=item, source_id=key)

    def test_visitor_item_can_be_changed(self):
        item = self.visitor_item(sources=("dragonhoard", "manavault"))

        response = self.client.post(self._url(item), {_all_include_row("Foil"): "add"})

        self.assertRedirects(response, self._url(item))
        self.assertEqual(self._item_source(item, "dragonhoard").title_include_patterns, ["Foil"])
        self.assertEqual(self._item_source(item, "manavault").title_include_patterns, ["Foil"])

    def test_seeded_item_is_refused_for_get_and_post(self):
        item_pk = SEED_ITEM_PKS[0]
        url = reverse("item_patterns", args=[item_pk])
        sources_url = reverse("item_sources", args=[item_pk])
        before = list(
            ItemSource.objects.filter(item_id=item_pk).values_list(
                "source_id", "title_include_patterns", "title_include_require_all"
            )
        )

        get_response = self.client.get(url)
        post_response = self.client.post(
            url, {_all_include_row("Foil"): "add", ALL_SOURCES_REQUIRE_ALL_FIELD: REQUIRE_ALL_ON}
        )

        for response in (get_response, post_response):
            self.assertRedirects(response, sources_url)
        followed = self.client.post(url, {}, follow=True)
        self.assertEqual(self.messages_text(followed), [PROTECTED_MESSAGE])
        after = list(
            ItemSource.objects.filter(item_id=item_pk).values_list(
                "source_id", "title_include_patterns", "title_include_require_all"
            )
        )
        self.assertEqual(after, before)

    def test_link_hidden_for_seeded_item_and_shown_for_visitor_item(self):
        seeded = self.client.get(reverse("item_sources", args=[SEED_ITEM_PKS[0]]))
        self.assertNotContains(seeded, "Edit Patterns")

        item = self.visitor_item(sources=("dragonhoard",))
        visitor = self.client.get(reverse("item_sources", args=[item.pk]))
        self.assertContains(visitor, "Edit Patterns")

    def test_renders_presets_without_free_text_or_regex_help(self):
        item = self.visitor_item(sources=("dragonhoard", "manavault"))
        ItemSource.objects.filter(item=item, source_id="dragonhoard").update(
            title_include_patterns=["Foil"]
        )

        response = self.client.get(self._url(item))

        self.assertNotContains(response, "<textarea")
        self.assertNotContains(response, "_manual")
        self.assertNotContains(response, REGEX_HELP_BUTTON)
        self.assertContains(response, 'name="all_sources_require_all"')

        form = response.context["form"]
        presets = set(dataset.preset_pattern_values())
        for group in [*form.source_pattern_groups, form.all_sources_group]:
            self.assertEqual({row["value"] for row in group["include_rows"]}, presets)
            self.assertEqual({row["value"] for row in group["exclude_rows"]}, presets)
            self.assertIsNone(group["include_manual_field"])
            self.assertIsNone(group["exclude_manual_field"])

        groups = {g["source"].key: g for g in form.source_pattern_groups}
        annotations = {
            row["value"]: row["annotation"] for row in groups["dragonhoard"]["include_rows"]
        }
        self.assertEqual(annotations.pop("Foil"), "Active")
        self.assertEqual(set(annotations.values()), {""})
        self.assertContains(response, "On 1 / 2 sources")
        self.assertContains(response, "On 0 / 2 sources")

    def test_non_preset_submission_saves_nothing(self):
        bad = "(a+)+$"
        item = self.visitor_item(sources=("dragonhoard", "manavault"))
        for field in (
            {ALL_SOURCES_INCLUDE_MANUAL_FIELD: bad},
            {ALL_SOURCES_EXCLUDE_MANUAL_FIELD: bad},
            {f"{SOURCE_INCLUDE_MANUAL_PREFIX}dragonhoard": bad},
            {f"{SOURCE_EXCLUDE_MANUAL_PREFIX}manavault": bad},
            {_include_row("dragonhoard", bad): "add"},
            {_exclude_row("manavault", bad): "add"},
            {_all_include_row(bad): "add"},
            {_all_exclude_row(bad): "add"},
        ):
            with self.subTest(field=field):
                response = self.client.post(
                    self._url(item),
                    {
                        **field,
                        ALL_SOURCES_REQUIRE_ALL_FIELD: REQUIRE_ALL_ON,
                        _all_include_row("Foil"): "add",
                    },
                )
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, "preset patterns")
                for key in ("dragonhoard", "manavault"):
                    item_source = self._item_source(item, key)
                    self.assertEqual(item_source.title_include_patterns, [])
                    self.assertEqual(item_source.title_exclude_patterns, [])
                    self.assertFalse(item_source.title_include_require_all)

    def test_require_all_change_saves(self):
        item = self.visitor_item(sources=("dragonhoard", "manavault"))

        self.client.post(self._url(item), {ALL_SOURCES_REQUIRE_ALL_FIELD: REQUIRE_ALL_ON})
        self.assertTrue(self._item_source(item, "dragonhoard").title_include_require_all)
        self.assertTrue(self._item_source(item, "manavault").title_include_require_all)

        self.client.post(self._url(item), {_require_all_checkbox("manavault"): "on"})
        self.assertFalse(self._item_source(item, "dragonhoard").title_include_require_all)
        self.assertTrue(self._item_source(item, "manavault").title_include_require_all)

    def test_single_source_form_saves_require_all_without_regex_help(self):
        item = self.visitor_item(sources=("dragonhoard",))
        item_source = self._item_source(item, "dragonhoard")
        url = reverse("edit_item_source", args=[item_source.pk])

        self.assertNotContains(self.client.get(url), REGEX_HELP_BUTTON)
        self.client.post(url, {"source": "dragonhoard", "title_include_require_all": "on"})

        item_source.refresh_from_db()
        self.assertTrue(item_source.title_include_require_all)

    def test_full_form_for_every_preset_source_stays_within_request_limits(self):
        keys = tuple(Source.objects.values_list("pk", flat=True))
        self.assertGreater(len(keys), 1)
        item = self.visitor_item(sources=keys)

        form = self.client.get(self._url(item)).context["form"]
        data = {
            name: BULK_EDIT_LEAVE
            for name in form.fields
            if name.startswith(
                (
                    SOURCE_INCLUDE_STATE_PREFIX,
                    SOURCE_EXCLUDE_STATE_PREFIX,
                    ALL_SOURCES_INCLUDE_STATE_PREFIX,
                    ALL_SOURCES_EXCLUDE_STATE_PREFIX,
                )
            )
        }
        presets = dataset.preset_pattern_values()
        data[_all_include_row(presets[0])] = "add"
        data[_exclude_row(keys[0], presets[1])] = "add"
        data[ALL_SOURCES_REQUIRE_ALL_FIELD] = REQUIRE_ALL_ON
        body = urlencode({**data, "csrfmiddlewaretoken": "x" * 64})

        self.assertLess(len(data) + 1, settings.DATA_UPLOAD_MAX_NUMBER_FIELDS)
        self.assertLess(len(body), settings.DATA_UPLOAD_MAX_MEMORY_SIZE)

        response = self.client.post(
            self._url(item), body, content_type="application/x-www-form-urlencoded"
        )

        self.assertRedirects(response, self._url(item))
        for key in keys:
            item_source = self._item_source(item, key)
            self.assertEqual(item_source.title_include_patterns, [presets[0]])
            self.assertTrue(item_source.title_include_require_all)
        self.assertEqual(self._item_source(item, keys[0]).title_exclude_patterns, [presets[1]])
