"""view_terms Source mode: Source-scoped price, delta, sparkline and filter links.

Task 1.3 of openspec/changes/view-terms-recent-and-source-filters. Data is read
from ``response.context`` where possible; HTML is asserted only for the hooks
the contract names (``data-testid="price-delta"``, ``data-source-option``).
"""

import html as html_lib
import json
import re
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from django.urls import reverse

from tracking.models import FetchJob, ItemSource, Source, Tag
from tracking.tests.base import AuthedClientTestCase
from tracking.tests.demo_base import DemoTestCase
from tracking.tests.factories import (
    make_item,
    make_item_source,
    make_search_result,
    make_source,
    make_web_update,
)

ANCHOR_RE = re.compile(r"<a\b([^>]*)>(.*?)</a>", re.S)
HREF_RE = re.compile(r'href="([^"]*)"')


def _anchors(content):
    """Every ``<a>`` with an href: ``{"attrs", "href", "text"}`` (href unescaped)."""
    found = []
    for match in ANCHOR_RE.finditer(content):
        attrs, inner = match.group(1), match.group(2)
        href = HREF_RE.search(attrs)
        if href is None:
            continue
        text = re.sub(r"<[^>]+>", "", inner).strip()
        found.append(
            {"attrs": attrs, "href": html_lib.unescape(href.group(1)), "text": text}
        )
    return found


def _query(href):
    """Query string of an href as ``{key: value}``; blank values kept."""
    parsed = parse_qs(urlsplit(href).query, keep_blank_values=True)
    return {key: values[0] for key, values in parsed.items()}


def _normalized(response):
    return re.sub(r"\s+", " ", response.content.decode())


class SourceViewCase(AuthedClientTestCase):
    """Two Sources (``a`` and ``b``) both linked to one item named ``widget``."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.alpha = make_source(
            key="a",
            name="Alpha Cards",
            parser_key="shopify",
            base_search_url="https://example.com/a?q={term}",
        )
        cls.beta = make_source(
            key="b",
            name="Beta Cards",
            parser_key="shopify",
            base_search_url="https://example.com/b?q={term}",
        )
        cls.item = make_item(text="widget", active=True)
        make_item_source(cls.item, cls.alpha)
        make_item_source(cls.item, cls.beta)

    def _result(self, source, title, price, *, update, instock=1, item=None):
        return make_search_result(
            item or self.item,
            source,
            update,
            title=title,
            price=price,
            instock=instock,
        )

    def _page(self, **params):
        return self.client.get(reverse("view_terms"), params)

    def _row(self, response, item=None):
        item = item or self.item
        rows = [row for row in response.context["object_list"] if row.pk == item.pk]
        self.assertEqual(len(rows), 1, "item should be listed")
        return rows[0]

    def _items_json(self, response):
        data = json.loads(response.context["items_json"])
        return {entry["id"]: entry["price_history"] for entry in data}


class SourcePriceReplacesLowestTests(SourceViewCase):
    def test_source_price_and_title_replace_lowest_overall(self):
        update = make_web_update()
        self._result(self.alpha, "widget Alpha 12", 12.00, update=update)
        self._result(self.beta, "widget Beta 9.50", 9.50, update=update)

        response = self._page(source="a")

        self.assertEqual(response.status_code, 200)
        row = self._row(response)
        self.assertEqual(row.source_price, 12.00)
        self.assertEqual(row.source_title, "widget Alpha 12")
        normalized = _normalized(response)
        self.assertIn("$12.00 [a]", normalized)
        self.assertContains(response, "widget Alpha 12")
        self.assertNotContains(response, "$9.50")

    def test_delta_is_signed_dollars_when_source_is_above_lowest(self):
        update = make_web_update()
        self._result(self.alpha, "widget Alpha 12", 12.00, update=update)
        self._result(self.beta, "widget Beta 9.50", 9.50, update=update)

        response = self._page(source="a")

        row = self._row(response)
        self.assertEqual(row.source_delta, 2.50)
        self.assertFalse(row.source_is_lowest)
        self.assertContains(response, '<span data-testid="price-delta">+$2.50</span>')
        self.assertNotContains(response, '<span data-testid="price-delta">Lowest</span>')

    def test_lowest_marker_when_source_is_cheapest(self):
        update = make_web_update()
        self._result(self.alpha, "widget Alpha 9.50", 9.50, update=update)
        self._result(self.beta, "widget Beta 12", 12.00, update=update)

        response = self._page(source="a")

        row = self._row(response)
        self.assertTrue(row.source_is_lowest)
        self.assertIsNone(row.source_delta)
        self.assertContains(response, '<span data-testid="price-delta">Lowest</span>')
        self.assertNotContains(response, "+$")

    def test_lowest_marker_when_another_source_ties_the_lowest(self):
        update = make_web_update()
        self._result(self.alpha, "widget Alpha 9.50", 9.50, update=update)
        self._result(self.beta, "widget Beta 9.50", 9.50, update=update)

        response = self._page(source="a")

        row = self._row(response)
        self.assertTrue(row.source_is_lowest)
        self.assertIsNone(row.source_delta)
        self.assertContains(response, '<span data-testid="price-delta">Lowest</span>')

    def test_no_delta_or_lowest_marker_in_all_view(self):
        update = make_web_update()
        self._result(self.alpha, "widget Alpha 12", 12.00, update=update)
        self._result(self.beta, "widget Beta 9.50", 9.50, update=update)

        response = self._page()

        row = self._row(response)
        self.assertIsNone(getattr(row, "source_delta", None))
        self.assertIsNone(getattr(row, "source_price", None))
        self.assertNotContains(response, 'data-testid="price-delta"')
        self.assertNotContains(response, "+$2.50")

    def test_unpriced_source_shows_no_price_and_no_delta(self):
        update = make_web_update()
        # Only ``b`` has a result; ``a`` is configured but never priced.
        self._result(self.beta, "widget Beta 9.50", 9.50, update=update)
        FetchJob.objects.create(
            webupdate=update,
            item=self.item,
            source=self.alpha,
            search_term=self.item.text,
            status=FetchJob.Status.SUCCESS,
            result_count=0,
            stored_count=0,
        )
        FetchJob.objects.create(
            webupdate=update,
            item=self.item,
            source=self.beta,
            search_term=self.item.text,
            status=FetchJob.Status.SUCCESS,
            result_count=1,
            stored_count=1,
        )

        response = self._page(source="a")

        self.assertEqual(response.status_code, 200)
        row = self._row(response)
        self.assertIsNone(row.source_price)
        self.assertIsNone(row.source_delta)
        self.assertNotContains(response, "$9.50")
        self.assertNotContains(response, 'data-testid="price-delta"')
        # Other data for the item is still shown: the status badge.
        self.assertContains(response, '<span class="badge text-bg-success">Updated</span>')

    def test_source_price_equals_default_price_for_winning_source(self):
        update = make_web_update()
        self._result(self.alpha, "widget Alpha 9.50", 9.50, update=update)
        self._result(self.beta, "widget Beta 12", 12.00, update=update)

        default_row = self._row(self._page())
        source_row = self._row(self._page(source="a"))

        self.assertEqual(default_row.latest_known_minprice_source, "a")
        self.assertEqual(source_row.source_price, default_row.latest_known_minprice)
        self.assertEqual(source_row.source_title, default_row.latest_known_minprice_title)

    def test_out_of_stock_thread_is_not_shown_as_source_price(self):
        first = make_web_update()
        second = make_web_update()
        self._result(self.alpha, "widget Alpha 8", 8.00, update=first, instock=1)
        # Same thread, now out of stock in the newest run.
        self._result(self.alpha, "widget Alpha 8", 8.00, update=second, instock=0)
        self._result(self.beta, "widget Beta 9.50", 9.50, update=second)

        response = self._page(source="a")

        row = self._row(response)
        self.assertIsNone(row.source_price)
        self.assertIsNone(row.source_delta)
        self.assertNotContains(response, "$8.00")
        self.assertNotContains(response, 'data-testid="price-delta"')

    def test_excluded_newest_row_falls_back_to_earlier_matching_row(self):
        ItemSource.objects.filter(item=self.item, source=self.alpha).update(
            title_exclude_patterns=["Refurb"]
        )
        first = make_web_update()
        second = make_web_update()
        self._result(self.alpha, "widget Alpha 10", 10.00, update=first)
        self._result(self.beta, "widget Beta 9.50", 9.50, update=first)
        # Newest in-stock row for ``a``, now excluded by the title pattern.
        self._result(self.alpha, "widget Alpha Refurb 8", 8.00, update=second)
        self._result(self.beta, "widget Beta 9.50", 9.50, update=second)

        response = self._page(source="a")

        row = self._row(response)
        self.assertEqual(row.source_price, 10.00)
        self.assertEqual(row.source_title, "widget Alpha 10")
        self.assertEqual(row.source_delta, 0.50)
        self.assertNotContains(response, "$8.00")

    def test_sparkline_json_carries_selected_sources_series(self):
        first = make_web_update()
        second = make_web_update()
        # ``a`` drops from 12 to 11; ``b`` stays at 9.50 and is the cheapest.
        self._result(self.alpha, "widget Alpha", 12.00, update=first)
        self._result(self.beta, "widget Beta", 9.50, update=first)
        self._result(self.alpha, "widget Alpha", 11.00, update=second)
        self._result(self.beta, "widget Beta", 9.50, update=second)

        source_history = self._items_json(self._page(source="a"))[self.item.pk]
        default_history = self._items_json(self._page())[self.item.pk]

        self.assertEqual([point["price"] for point in source_history], [12.00, 11.00])
        self.assertEqual([point["price"] for point in default_history], [9.50, 9.50])

    def test_updated_badge_stays_item_level_under_a_source(self):
        first = make_web_update()
        second = make_web_update()
        self._result(self.alpha, "widget Alpha 12", 12.00, update=first)
        self._result(self.beta, "widget Beta 9.50", 9.50, update=first)
        # Newest run stores a new price only from ``b``.
        self._result(self.beta, "widget Beta 9", 9.00, update=second)
        for update, a_jobs, b_jobs in (
            (first, (1, 1), (1, 1)),
            (second, (0, 0), (1, 1)),
        ):
            for source, (result_count, stored_count) in (
                (self.alpha, a_jobs),
                (self.beta, b_jobs),
            ):
                FetchJob.objects.create(
                    webupdate=update,
                    item=self.item,
                    source=source,
                    search_term=self.item.text,
                    status=FetchJob.Status.SUCCESS,
                    result_count=result_count,
                    stored_count=stored_count,
                )

        default_row = self._row(self._page())
        source_response = self._page(source="a")
        source_row = self._row(source_response)

        self.assertEqual(default_row.list_status, "updated")
        self.assertEqual(source_row.list_status, "updated")
        self.assertContains(
            source_response, '<span class="badge text-bg-success">Updated</span>'
        )

    def test_update_all_active_is_not_scoped_by_filters(self):
        with mock.patch("tracking.views.dispatch_fan_out") as fan_out:
            fan_out.return_value = make_web_update()

            self.client.post(
                reverse("update") + "?recent=1&source=a",
                {"mode": "all"},
            )

        fan_out.assert_called_once()
        self.assertIsNone(fan_out.call_args.kwargs.get("item_ids"))


class FilterLinkTests(SourceViewCase):
    def setUp(self):
        super().setUp()
        self.tag = Tag.objects.create(name="Pinned Set")
        self.item.tags.add(self.tag)

    def test_tag_links_keep_recent_and_source_and_drop_update(self):
        response = self._page(recent="1", source="a", update="77")

        anchors = _anchors(response.content.decode())
        tag_link = next(a for a in anchors if a["text"] == self.tag.name)
        all_link = next(
            a for a in anchors if a["text"] == "All" and "data-source-option" not in a["attrs"]
        )
        self.assertEqual(
            _query(tag_link["href"]),
            {"tag": str(self.tag.pk), "recent": "1", "source": "a"},
        )
        self.assertEqual(_query(all_link["href"]), {"recent": "1", "source": "a"})

    def test_source_option_links_keep_recent_and_drop_update(self):
        response = self._page(recent="1", source="a", update="77")

        options = [a for a in _anchors(response.content.decode()) if "data-source-option" in a["attrs"]]
        self.assertTrue(options, "Source option buttons should be rendered")
        for option in options:
            query = _query(option["href"])
            self.assertNotIn("update", query)
            self.assertEqual(query.get("recent"), "1")

    def test_filter_row_renders_source_option_buttons_for_each_source(self):
        response = self._page()

        keys = [
            re.search(r'data-source-option="([^"]*)"', a["attrs"]).group(1)
            for a in _anchors(response.content.decode())
            if "data-source-option" in a["attrs"]
        ]
        self.assertEqual(keys[0], "")
        self.assertEqual(sorted(keys[1:]), ["a", "b"])


class DemoSourceOptionTests(DemoTestCase):
    def test_source_option_buttons_work_in_demo_mode(self):
        item = self.visitor_item("Probe Widget", sources=("dragonhoard", "manavault"))
        update = make_web_update()
        dragon = Source.objects.get(key="dragonhoard")
        mana = Source.objects.get(key="manavault")
        make_search_result(item, dragon, update, title="Probe Widget Dragon", price=12.00)
        make_search_result(item, mana, update, title="Probe Widget Mana", price=9.50)

        response = self.client.get(reverse("view_terms"), {"source": "dragonhoard"})

        self.assertEqual(response.status_code, 200)
        row = next(r for r in response.context["object_list"] if r.pk == item.pk)
        self.assertEqual(row.source_price, 12.00)
        self.assertEqual(row.source_delta, 2.50)
        self.assertContains(response, '<span data-testid="price-delta">+$2.50</span>')

        anchors = _anchors(response.content.decode())
        options = {
            re.search(r'data-source-option="([^"]*)"', a["attrs"]).group(1): a["href"]
            for a in anchors
            if "data-source-option" in a["attrs"]
        }
        self.assertIn("manavault", options)

        followed = self.client.get(options["manavault"])
        self.assertEqual(followed.status_code, 200)
        mana_row = next(r for r in followed.context["object_list"] if r.pk == item.pk)
        self.assertEqual(mana_row.source_price, 9.50)
        self.assertTrue(mana_row.source_is_lowest)
        self.assertContains(followed, '<span data-testid="price-delta">Lowest</span>')

        all_href = options[""]
        everything = self.client.get(all_href)
        self.assertEqual(everything.status_code, 200)
        self.assertNotContains(everything, 'data-testid="price-delta"')


class SortCarryOverLinkTests(SourceViewCase):
    """Server-rendered filter links keep the sort (the clicking itself is JS)."""

    def setUp(self):
        super().setUp()
        self.item.tags.add(Tag.objects.create(name="Pinned Set"))

    def _filter_links(self, response):
        return [
            a for a in _anchors(response.content.decode()) if "js-keep-sort" in a["attrs"]
        ]

    def test_filter_links_keep_sort_and_dir(self):
        links = self._filter_links(self._page(sort="price", dir="desc", source="a"))

        # Toggle, All + two Sources, tag All + one tag.
        self.assertEqual(len(links), 6)
        for link in links:
            query = _query(link["href"])
            self.assertEqual((query.get("sort"), query.get("dir")), ("price", "desc"))

    def test_clear_filters_link_keeps_sort_and_dir(self):
        response = self._page(sort="price", dir="asc", recent="1")

        clear = next(
            a for a in self._filter_links(response) if a["text"] == "Clear filters"
        )
        self.assertEqual(_query(clear["href"]), {"sort": "price", "dir": "asc"})

    def test_unrecognised_sort_renders_normally(self):
        response = self._page(sort="nonsense", dir="sideways")

        self.assertEqual(response.status_code, 200)
        self._row(response)
