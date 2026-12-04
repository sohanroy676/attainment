from django.urls import path

from . import views

app_name = "imports"

urlpatterns = [
    path("", views.choose_section, name="choose"),
    path("roster/<uuid:section_id>/", views.upload, name="upload"),
    path("historic/<uuid:batch_id>/", views.historic_upload, name="historic"),
    path(
        "historic-course/<uuid:offering_id>/",
        views.course_historic_upload,
        name="historic_course",
    ),
    path("<uuid:batch_id>/", views.preview, name="preview"),
]
