from django.urls import path

from . import views

app_name = "results"

urlpatterns = [
    path("method-preview/<uuid:version_id>/", views.method_preview, name="method_preview"),
    path("batch/<uuid:batch_id>/", views.batch_page, name="batch"),
    path("trend/<uuid:course_id>/", views.course_trend_page, name="course_trend"),
    path("<uuid:offering_id>/compare/", views.course_compare_page, name="course_compare"),
    path("batch/<uuid:batch_id>/compare/", views.batch_compare_page, name="batch_compare"),
    path("batch/<uuid:batch_id>/gaps/", views.batch_gaps_page, name="batch_gaps"),
    path("batch/<uuid:batch_id>/inputs/", views.batch_inputs_page, name="batch_inputs"),
    path("<uuid:offering_id>/", views.course_page, name="course"),
    path("<uuid:offering_id>/gaps/", views.course_gaps_page, name="gaps"),
    path("<uuid:offering_id>/recalculate/", views.recalculate, name="recalculate"),
    path("<uuid:offering_id>/section/<uuid:section_id>/", views.section_page, name="section"),
    path("<uuid:offering_id>/indirect/", views.indirect_page, name="indirect"),
    path("<uuid:offering_id>/export.xlsx", views.export, name="export"),
    path("run/<uuid:run_id>/explain/", views.explain_page, name="explain"),
]
