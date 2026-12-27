"""view_terms filters: Recently updated toggle and single-Source filter (tasks 1.1, 1.2).

Written tests-first against openspec/changes/view-terms-recent-and-source-filters.
Pricing, deltas, sparklines and tag-link hrefs are covered by other tests.
"""

import re
from html import unescape
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from django.contrib.messages import get_messages
from django.urls import reverse

from tracking.models import FetchJob, Tag
from tracking.tests.base import AuthedClientTestCase
from tracking.tests.factories import (
    make_item,
    make_item_source,
    make_source,
    make_web_update,
)

_ANCHOR_RE = re.compile(r"<a\b[^>]*>", re.S)
_ATTR_RE = re.compile(r'([\w-]+)="([^"]*)"')
_SOURCE_OPTION_RE = re.compile(
    r'<a\b[^>]*data-source-option="([^"]*)"[^>]*>(.*?)</a>', re.S
)


def _anchors(html):
    """Yield each opening <a> tag as a dict of unescaped attributes."""
    for tag in _ANCHOR_RE.findall(html):
        yield {name: unescape(value) for name, value in _ATTR_RE.findall(tag)}


def _find_anchor(html, **attrs):
    """Return the first <a> whose attributes include all of ``attrs``, or None."""
    for anchor in _anchors(html):
        if all(anchor.get(name) == value for name, value in attrs.items()):
            return anchor
    return None


def _query_keys(href):
    return set(parse_qs(urlsplit(href).query, keep_blank_values=True))


def _row_for(html, text):
    """Return the table row (<tr> chunk) that contains ``text``."""
    for chunk in html.split("<tr")[1:]:
        if text in chunk:
            return chunk
    raise AssertionError(f"no table row contains {text!r}")


def _listed_texts(response):
    return {item.text for item in response.context["object_list"]}


def _option_keys(response):
    return [option["key"] for option in response.context["source_options"]]


def _source_button_keys(html):
    return [match.group(1) for match in _SOURCE_OPTION_RE.finditer(html)]


def _status_job(webupdate, item, source, *, status=FetchJob.Status.SUCCESS,
                result_count=0, stored_count=0):
    return FetchJob.objects.create(
        webupdate=webupdate,
        item=item,
        source=source,
        search_term=item.text,
        status=status,
        result_count=result_count,
        stored_count=stored_count,
    )


class RecentlyUpdatedToggleTests(AuthedClientTestCase):
    """Task 1.1: the Recently updated toggle, with one item per list status."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.src = make_source("a", name="Alpha Vendor", parser_key="shopify")
        update = make_web_update()

        cls.updated = make_item("Quartz lamp")
        make_item_source(cls.updated, cls.src)
        _status_job(update, cls.updated, cls.src, result_count=1, stored_count=1)

        cls.unchanged = make_item("Basalt lamp")
        make_item_source(cls.unchanged, cls.src)
        _status_job(update, cls.unchanged, cls.src, result_count=1, stored_count=0)

        cls.failed = make_item("Cobalt lamp")
        make_item_source(cls.failed, cls.src)
        _status_job(update, cls.failed, cls.src,
                    status=FetchJob.Status.HTTP_ERROR)

        cls.no_matches = make_item("Marble lamp")
        make_item_source(cls.no_matches, cls.src)
        _status_job(update, cls.no_matches, cls.src, result_count=0, stored_count=0)

        cls.never = make_item("Granite lamp")
        make_item_source(cls.never, cls.src)

    def test_toggle_is_off_by_default_and_every_status_is_shown(self):
        response = self.client.get(reverse("view_terms"))
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context["recent_on"])
        self.assertEqual(
            _listed_texts(response),
            {"Quartz lamp", "Basalt lamp", "Cobalt lamp", "Marble lamp", "Granite lamp"},
        )
        toggle = _find_anchor(response.content.decode(), id="recent-toggle")
        self.assertIsNotNone(toggle, "Recently updated toggle is not rendered")
        self.assertEqual(toggle.get("aria-pressed"), "false")

    def test_recent_one_shows_only_updated_items(self):
        response = self.client.get(reverse("view_terms"), {"recent": "1"})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["recent_on"])
        self.assertEqual(_listed_texts(response), {"Quartz lamp"})

    def test_other_recent_values_leave_the_toggle_off(self):
        for value in ("0", "true", "yes"):
            with self.subTest(recent=value):
                response = self.client.get(reverse("view_terms"), {"recent": value})
                self.assertFalse(response.context["recent_on"])
                self.assertEqual(len(response.context["object_list"]), 5)

    def test_toggle_state_survives_reload(self):
        url = reverse("view_terms")
        first = self.client.get(url, {"recent": "1"})
        second = self.client.get(url, {"recent": "1"})
        for response in (first, second):
            self.assertTrue(response.context["recent_on"])
            self.assertEqual(_listed_texts(response), {"Quartz lamp"})
            toggle = _find_anchor(response.content.decode(), id="recent-toggle")
            self.assertIsNotNone(toggle, "Recently updated toggle is not rendered")
            self.assertEqual(toggle.get("aria-pressed"), "true")

    def test_toggle_link_flips_the_recent_parameter(self):
        on_html = self.client.get(reverse("view_terms"), {"recent": "1"}).content.decode()
        off_html = self.client.get(reverse("view_terms")).content.decode()

        on_toggle = _find_anchor(on_html, id="recent-toggle")
        self.assertIsNotNone(on_toggle, "Recently updated toggle is not rendered")
        self.assertNotIn("recent", _query_keys(on_toggle["href"]))

        off_toggle = _find_anchor(off_html, id="recent-toggle")
        self.assertIsNotNone(off_toggle, "Recently updated toggle is not rendered")
        self.assertIn("recent", _query_keys(off_toggle["href"]))


class RecentlyUpdatedEmptyStateTests(AuthedClientTestCase):
    """Task 1.1: a filter that hides everything gets a clear message, not the prompt."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.src = make_source("a", name="Alpha Vendor", parser_key="shopify")
        update = make_web_update()
        cls.unchanged = make_item("Basalt lamp")
        make_item_source(cls.unchanged, cls.src)
        _status_job(update, cls.unchanged, cls.src, result_count=1, stored_count=0)
        cls.never = make_item("Granite lamp")
        make_item_source(cls.never, cls.src)

    def test_no_updated_items_shows_filtered_message_with_clear_link(self):
        response = self.client.get(reverse("view_terms"), {"recent": "1"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.context["object_list"]), 0)
        self.assertTrue(response.context["filters_active"])

        html = response.content.decode()
        self.assertIn("No items match the current filters", html)
        self.assertNotIn("No search terms yet", html)

        clear = _find_anchor(html, id="clear-filters")
        self.assertIsNotNone(clear, "clear-filters link is not rendered")
        keys = _query_keys(clear["href"])
        self.assertNotIn("recent", keys)
        self.assertNotIn("source", keys)


class EmptyDatabaseStateTests(AuthedClientTestCase):
    """Task 1.1 guard: with no items at all the existing prompt is kept."""

    def test_no_items_at_all_still_shows_the_no_search_terms_prompt(self):
        response = self.client.get(reverse("view_terms"))
        html = response.content.decode()
        self.assertIn("No search terms yet", html)
        self.assertNotIn("No items match the current filters", html)


class SourceFilterTests(AuthedClientTestCase):
    """Task 1.2: the single-Source filter, options and item membership."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.src_a = make_source("a", name="Alpha Vendor", parser_key="shopify")
        cls.src_b = make_source("b", name="Bravo Vendor", parser_key="shopify")
        cls.src_c = make_source("c", name="Charlie Vendor", parser_key="shopify")
        cls.src_d = make_source("d", name="Delta Vendor", parser_key="shopify")
        update = make_web_update()

        # Alder: linked a and b, Updated (a stored row in the latest run).
        cls.alder = make_item("Alder bench")
        make_item_source(cls.alder, cls.src_a)
        make_item_source(cls.alder, cls.src_b)
        _status_job(update, cls.alder, cls.src_a, result_count=1, stored_count=1)
        _status_job(update, cls.alder, cls.src_b, result_count=1, stored_count=0)

        # Birch: linked b and c, never checked.
        cls.birch = make_item("Birch bench")
        make_item_source(cls.birch, cls.src_b)
        make_item_source(cls.birch, cls.src_c)

        # Aspen: linked a only, never checked, so a configured Source with no price.
        cls.aspen = make_item("Aspen bench")
        make_item_source(cls.aspen, cls.src_a)

    def test_all_is_present_and_selected_by_default(self):
        response = self.client.get(reverse("view_terms"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["selected_source"], "")

        html = response.content.decode()
        all_button = _find_anchor(html, **{"data-source-option": ""})
        self.assertIsNotNone(all_button, "All source button is not rendered")
        self.assertEqual(all_button.get("aria-pressed"), "true")
        self.assertEqual(_source_button_keys(html)[0], "", "All must come first")

    def test_options_are_the_union_of_listed_items_sources(self):
        response = self.client.get(reverse("view_terms"))
        self.assertEqual(_option_keys(response), ["a", "b", "c"])
        html = response.content.decode()
        self.assertIsNone(_find_anchor(html, **{"data-source-option": "d"}),
                          "Source d is linked to no listed item and must not be offered")

    def test_options_are_labelled_with_source_names(self):
        response = self.client.get(reverse("view_terms"))
        self.assertEqual(
            [option["label"] for option in response.context["source_options"]],
            ["Alpha Vendor", "Bravo Vendor", "Charlie Vendor"],
        )
        html = response.content.decode()
        labels = {key: re.sub(r"<[^>]+>", "", text).strip()
                  for key, text in _SOURCE_OPTION_RE.findall(html)}
        self.assertEqual(labels.get("b"), "Bravo Vendor")

    def test_options_do_not_shrink_under_recent_or_a_selected_source(self):
        for params in ({"recent": "1"}, {"source": "a"}, {"source": "c"}):
            with self.subTest(params=params):
                response = self.client.get(reverse("view_terms"), params)
                self.assertEqual(_option_keys(response), ["a", "b", "c"])

    def test_unknown_source_falls_back_to_all(self):
        response = self.client.get(reverse("view_terms"), {"source": "zz"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["selected_source"], "")
        self.assertEqual(
            _listed_texts(response), {"Alder bench", "Birch bench", "Aspen bench"}
        )
        html = response.content.decode()
        all_button = _find_anchor(html, **{"data-source-option": ""})
        self.assertEqual(all_button.get("aria-pressed"), "true")

    def test_selected_source_lists_only_items_that_have_it(self):
        response_c = self.client.get(reverse("view_terms"), {"source": "c"})
        self.assertEqual(response_c.context["selected_source"], "c")
        self.assertEqual(_listed_texts(response_c), {"Birch bench"})

        response_a = self.client.get(reverse("view_terms"), {"source": "a"})
        self.assertEqual(response_a.context["selected_source"], "a")
        self.assertEqual(_listed_texts(response_a), {"Alder bench", "Aspen bench"})

    def test_configured_source_without_price_still_lists_item_with_dash_and_no_delta(self):
        response = self.client.get(reverse("view_terms"), {"source": "a"})
        self.assertIn("Aspen bench", _listed_texts(response))
        html = response.content.decode()
        aspen_row = _row_for(html, "Aspen bench")
        self.assertIn("—", aspen_row)
        self.assertNotIn('data-testid="price-delta"', aspen_row)

    def test_options_follow_the_tag_filter(self):
        tag = Tag.objects.create(name="Shelf")
        ebony = make_item("Ebony bench")
        make_item_source(ebony, self.src_a)
        ebony.tags.add(tag)

        response = self.client.get(reverse("view_terms"), {"tag": tag.pk})
        self.assertEqual(_listed_texts(response), {"Ebony bench"})
        self.assertEqual(_option_keys(response), ["a"])


class NoSourcesTests(AuthedClientTestCase):
    """Task 1.2: All is present and default when no listed item has a Source."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        make_item("Loose bench")  # no ItemSource rows at all

    def test_all_is_present_and_default_with_no_options(self):
        response = self.client.get(reverse("view_terms"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(_option_keys(response), [])
        self.assertEqual(response.context["selected_source"], "")
        html = response.content.decode()
        all_button = _find_anchor(html, **{"data-source-option": ""})
        self.assertIsNotNone(all_button, "All source button is not rendered")
        self.assertEqual(all_button.get("aria-pressed"), "true")

    def test_unknown_source_with_no_options_is_still_all(self):
        response = self.client.get(reverse("view_terms"), {"source": "a"})
        self.assertEqual(response.context["selected_source"], "")
        self.assertEqual(_listed_texts(response), {"Loose bench"})


class SourceOptionOrderTests(AuthedClientTestCase):
    """Task 1.2: options are ordered by Source name, not by key."""

    def test_options_are_ordered_by_source_name(self):
        zulu = make_source("m", name="Zulu Vendor", parser_key="shopify")
        alpha = make_source("n", name="Alpha Vendor", parser_key="shopify")
        item = make_item("Hazel bench")
        make_item_source(item, zulu)
        make_item_source(item, alpha)

        response = self.client.get(reverse("view_terms"))
        self.assertEqual(_option_keys(response), ["n", "m"])
        self.assertEqual(
            [option["label"] for option in response.context["source_options"]],
            ["Alpha Vendor", "Zulu Vendor"],
        )


class CombinedFilterTests(AuthedClientTestCase):
    """Task 1.2: recent, source and tag applied together."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.src_a = make_source("a", name="Alpha Vendor", parser_key="shopify")
        cls.src_b = make_source("b", name="Bravo Vendor", parser_key="shopify")
        cls.tag = Tag.objects.create(name="Shelf")
        update = make_web_update()

        # X: tagged, linked a, Updated -> the only item that passes every filter.
        cls.x = make_item("Xenon bench")
        make_item_source(cls.x, cls.src_a)
        cls.x.tags.add(cls.tag)
        _status_job(update, cls.x, cls.src_a, result_count=1, stored_count=1)

        # Y: tagged, linked a, Unchanged -> fails recent.
        cls.y = make_item("Yarrow bench")
        make_item_source(cls.y, cls.src_a)
        cls.y.tags.add(cls.tag)
        _status_job(update, cls.y, cls.src_a, result_count=1, stored_count=0)

        # Z: untagged, linked a, Updated -> fails tag.
        cls.z = make_item("Zinnia bench")
        make_item_source(cls.z, cls.src_a)
        _status_job(update, cls.z, cls.src_a, result_count=1, stored_count=1)

        # W: tagged, Updated, linked only b -> fails source.
        cls.w = make_item("Walnut bench")
        make_item_source(cls.w, cls.src_b)
        cls.w.tags.add(cls.tag)
        _status_job(update, cls.w, cls.src_b, result_count=1, stored_count=1)

    def test_recent_source_and_tag_apply_together(self):
        response = self.client.get(
            reverse("view_terms"),
            {"recent": "1", "source": "a", "tag": self.tag.pk},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(_listed_texts(response), {"Xenon bench"})

    def test_recent_and_source_without_tag(self):
        response = self.client.get(reverse("view_terms"), {"recent": "1", "source": "a"})
        self.assertEqual(_listed_texts(response), {"Xenon bench", "Zinnia bench"})


class UpdateAllActiveIgnoresFiltersTests(AuthedClientTestCase):
    """Task 1.3 scope: Update All Active is not limited by the filters."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.src = make_source("a", name="Alpha Vendor", parser_key="shopify")
        update = make_web_update()
        cls.shown = make_item("Quartz lamp")
        make_item_source(cls.shown, cls.src)
        _status_job(update, cls.shown, cls.src, result_count=1, stored_count=1)
        cls.hidden = make_item("Granite lamp")
        make_item_source(cls.hidden, cls.src)

    def test_update_all_active_is_not_scoped_by_filters(self):
        filtered = self.client.get(reverse("view_terms"), {"recent": "1", "source": "a"})
        self.assertEqual(_listed_texts(filtered), {"Quartz lamp"})

        with mock.patch("tracking.views.dispatch_fan_out") as fan_out:
            fan_out.return_value = mock.MagicMock(pk=1)
            response = self.client.post(reverse("update"), {"mode": "all"})

        self.assertEqual(response.status_code, 302)
        fan_out.assert_called_once()
        self.assertIsNone(fan_out.call_args.kwargs.get("item_ids"))
        messages = [str(m) for m in get_messages(response.wsgi_request)]
        self.assertTrue(
            any("for 2 item(s)" in message for message in messages),
            f"expected both active items to be counted, got {messages!r}",
        )
