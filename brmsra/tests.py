from csv import DictWriter
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from brmsra.models import BRMPhotos
from locations.models import Location


class BRMPhotosLoadTests(TestCase):
    def test_photo_can_be_assigned_to_a_location(self):
        location = Location.objects.create(name="Surbiton")
        photo = BRMPhotos.objects.create(
            reference_number="000005",
            location_name="Surbiton, Greater London",
            location=location,
        )

        self.assertEqual(photo.location, location)
        self.assertEqual(list(location.brmphotos.all()), [photo])

    def test_pipe_delimited_csv_is_loaded_and_updated(self):
        headers = [
            "Reference Number",
            "Sort Date",
            "Title",
            "Description",
            "Tags",
            "Company",
            "Class",
            "Date",
            "Number",
            "Name",
            "Location",
            "Train Working",
            "OtherInformation",
            "Photographer",
            "Day of Week",
            "Holiday",
        ]
        record = {
            "Reference Number": "000005",
            "Sort Date": "08/07/1950",
            "Title": "A railway photograph",
            "Description": "Description",
            "Tags": "Stations",
            "Company": "BR(S)",
            "Class": "MN",
            "Date": "08 Jul 1950",
            "Number": "35001",
            "Name": "Channel Packet",
            "Location": "Surbiton",
            "Train Working": "Up passenger service",
            "OtherInformation": "Additional details",
            "Photographer": "J.H.W. Kent",
            "Day of Week": "Saturday",
            "Holiday": "",
        }

        with TemporaryDirectory() as directory:
            csv_path = Path(directory) / "photos.csv"

            def write_csv():
                with csv_path.open("w", encoding="utf-8", newline="") as file:
                    writer = DictWriter(file, fieldnames=headers, delimiter="|")
                    writer.writeheader()
                    writer.writerow(record)
                    writer.writerow({**record, "Reference Number": ""})

            write_csv()
            with patch(
                "brmsra.management.commands.brmphotos_load.INPUTFILE",
                str(csv_path),
            ):
                call_command("brmphotos_load")

            photo = BRMPhotos.objects.get(reference_number="000005")
            self.assertEqual(photo.title, "A railway photograph")
            self.assertEqual(photo.description, "Description")
            self.assertEqual(photo.tags, "Stations")
            self.assertEqual(photo.lococlass, "MN")
            self.assertEqual(photo.location_name, "Surbiton")
            self.assertEqual(photo.other_information, "Additional details")
            self.assertEqual(BRMPhotos.objects.count(), 1)

            selected_location = Location.objects.create(name="Surbiton")
            photo.location = selected_location
            photo.save(update_fields=["location"])
            record["Title"] = "Updated title"
            write_csv()
            with patch(
                "brmsra.management.commands.brmphotos_load.INPUTFILE",
                str(csv_path),
            ):
                call_command("brmphotos_load")

            photo.refresh_from_db()
            self.assertEqual(photo.title, "Updated title")
            self.assertEqual(photo.location, selected_location)
            self.assertEqual(BRMPhotos.objects.count(), 1)


class BRMPhotosLocationUpdateTests(TestCase):
    def write_match_csv(self, directory, rows):
        csv_path = Path(directory) / "matches.csv"
        with csv_path.open("w", encoding="utf-8", newline="") as file:
            writer = DictWriter(
                file, fieldnames=["Reference Number", "fuzzy_match"]
            )
            writer.writeheader()
            writer.writerows(rows)
        return csv_path

    def test_assigns_matched_slugs_and_leaves_blank_matches_unchanged(self):
        location = Location.objects.create(name="Surbiton")
        previous_location = Location.objects.create(name="Other Place")
        matched_photo = BRMPhotos.objects.create(
            reference_number="000001", location=previous_location
        )
        unmatched_photo = BRMPhotos.objects.create(
            reference_number="000002", location=previous_location
        )

        with TemporaryDirectory() as directory:
            csv_path = self.write_match_csv(
                directory,
                [
                    {"Reference Number": "000001", "fuzzy_match": location.slug},
                    {"Reference Number": "000002", "fuzzy_match": ""},
                ],
            )
            call_command("brmphotos_update_locations", str(csv_path), dry_run=True)

            matched_photo.refresh_from_db()
            self.assertEqual(matched_photo.location, previous_location)

            call_command("brmphotos_update_locations", str(csv_path))

        matched_photo.refresh_from_db()
        unmatched_photo.refresh_from_db()
        self.assertEqual(matched_photo.location, location)
        self.assertEqual(unmatched_photo.location, previous_location)

    def test_unknown_slug_fails_without_changing_photo_locations(self):
        previous_location = Location.objects.create(name="Other Place")
        photo = BRMPhotos.objects.create(
            reference_number="000001", location=previous_location
        )

        with TemporaryDirectory() as directory:
            csv_path = self.write_match_csv(
                directory,
                [{"Reference Number": "000001", "fuzzy_match": "unknown_slug"}],
            )
            with self.assertRaises(CommandError):
                call_command("brmphotos_update_locations", str(csv_path))

        photo.refresh_from_db()
        self.assertEqual(photo.location, previous_location)

    def test_duplicate_slug_uses_first_location_and_reports_selection(self):
        first_location = Location.objects.create(name="First Place")
        second_location = Location.objects.create(name="Second Place")
        Location.objects.filter(pk=second_location.pk).update(
            slug=first_location.slug
        )
        photo = BRMPhotos.objects.create(reference_number="000001")
        output = StringIO()

        with TemporaryDirectory() as directory:
            csv_path = self.write_match_csv(
                directory,
                [{"Reference Number": "000001", "fuzzy_match": first_location.slug}],
            )
            call_command(
                "brmphotos_update_locations", str(csv_path), stdout=output
            )

        photo.refresh_from_db()
        self.assertEqual(photo.location, first_location)
        self.assertIn("matched 2 locations", output.getvalue())
        self.assertIn(f"location ID {first_location.pk}", output.getvalue())
