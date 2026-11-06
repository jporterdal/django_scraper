from django.urls import path

from . import views

urlpatterns = [
    path("", views.index, name="tracking_index"),
    path("add_term/", views.SearchableCreateView.as_view(), name="add_term"),
    path("bulk_add/", views.BulkAddItemsView.as_view(), name="bulk_add"),
    path("bulk_edit/", views.BulkEditItemsView.as_view(), name="bulk_edit_items"),
    path("edit_term/<int:pk>/", views.SearchableUpdateView.as_view(), name="edit_term"),
    path("view_terms/", views.SearchableListView.as_view(), name="view_terms"),
    path("item/<int:pk>/", views.SearchableItemDetailView.as_view(), name="item_detail"),
    path("item/<int:pk>/export.csv", views.export_item_csv, name="export_item_csv"),
    path("item/<int:pk>/export.json", views.export_item_json, name="export_item_json"),
    path("item/<int:pk>/metadata/retry/", views.MetadataRetryView.as_view(), name="metadata_retry"),
    path(
        "item/<int:pk>/metadata/select_candidate/",
        views.MetadataSelectCandidateView.as_view(),
        name="metadata_select_candidate",
    ),
    path(
        "item/<int:pk>/metadata/set_external_id/",
        views.MetadataSetExternalIdView.as_view(),
        name="metadata_set_external_id",
    ),
    path("tags/", views.TagListView.as_view(), name="view_tags"),
    path("tags/add/", views.TagCreateView.as_view(), name="add_tag"),
    path("tags/<int:pk>/edit/", views.TagUpdateView.as_view(), name="edit_tag"),
    path("tags/<int:pk>/delete/", views.TagDeleteView.as_view(), name="delete_tag"),
    path("sources/", views.SourceListView.as_view(), name="view_sources"),
    path("sources/add/", views.SourceCreateView.as_view(), name="add_source"),
    path("sources/<str:pk>/edit/", views.SourceUpdateView.as_view(), name="edit_source"),
    path("sources/<str:pk>/delete/", views.SourceDeleteView.as_view(), name="delete_source"),
    path("item/<int:pk>/sources/", views.ItemSourceListView.as_view(), name="item_sources"),
    path("item/<int:pk>/patterns/", views.ItemPatternsView.as_view(), name="item_patterns"),
    path("item/<int:pk>/sources/add/", views.ItemSourceCreateView.as_view(), name="add_item_source"),
    path("item_source/<int:pk>/edit/", views.ItemSourceUpdateView.as_view(), name="edit_item_source"),
    path("item_source/<int:pk>/delete/", views.ItemSourceDeleteView.as_view(), name="delete_item_source"),
    # Scrape-run history. Schedules live under /schedules/.
    path("view_updates/", views.WebUpdateListView.as_view(), name="view_updates"),
    path(
        "view_updates/<int:pk>/jobs/",
        views.WebUpdateFetchJobsPartialView.as_view(),
        name="webupdate_fetch_jobs",
    ),
    # Recurring schedules. ``add_update`` is kept as an alias
    # for the schedule create view so existing links keep resolving.
    path("add_update/", views.UpdateScheduleCreateView.as_view(), name="add_update"),
    path("schedules/", views.UpdateScheduleListView.as_view(), name="view_schedules"),
    path("schedules/add/", views.UpdateScheduleCreateView.as_view(), name="add_schedule"),
    path("schedules/<int:pk>/edit/", views.UpdateScheduleUpdateView.as_view(), name="edit_schedule"),
    path("schedules/<int:pk>/delete/", views.UpdateScheduleDeleteView.as_view(), name="delete_schedule"),
    path("update/", views.UpdateFromWebView.as_view(), name="update"),
    path("update/<int:pk>/progress/", views.UpdateProgressView.as_view(), name="update_progress"),
]