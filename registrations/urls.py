from django.urls import path

from . import views

app_name = "registrations"

urlpatterns = [
    path("", views.register, name="register"),
    path("thanks/", views.thanks, name="thanks"),
]
