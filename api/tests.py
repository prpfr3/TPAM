from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APIRequestFactory, force_authenticate

from api.views import location as location_search_view


class LocationSearchApiTests(SimpleTestCase):
    def setUp(self):
        self.factory = APIRequestFactory()

    def get_location_response(self, search_term):
        request = self.factory.get(
            reverse("api:location", kwargs={"string": search_term})
        )
        force_authenticate(
            request, user=SimpleNamespace(is_authenticated=True)
        )
        return location_search_view(request, string=search_term)

    @patch("api.views.Location.objects.filter")
    def test_search_matches_alternate_names_and_returns_display_name(
        self, mock_filter
    ):
        location = SimpleNamespace(
            pk=1, display_name="London Victoria", wikislug="London_Victoria"
        )
        mock_filter.return_value.order_by.return_value = [location]

        response = self.get_location_response("Railway")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            response.data,
            [
                {
                    "id": location.pk,
                    "name": "London Victoria",
                    "wikislug": "London_Victoria",
                }
            ],
        )

    @patch("api.views.Location.objects.filter")
    def test_search_returns_not_found_when_no_location_matches(self, mock_filter):
        mock_filter.return_value.order_by.return_value = []

        response = self.get_location_response("No Such Place")

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
