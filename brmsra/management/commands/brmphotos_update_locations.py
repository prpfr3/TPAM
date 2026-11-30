import csv
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from brmsra.models import BRMPhotos
from locations.models import Location

# python manage.py brmphotos_update_locations "C:\\Users\\paulf\\OneDrive\\Documents\\Bluebell Railway\\Southern Railway Archive\\2611SRA_IM_loc_fk.csv" --dry-run 


class Command(BaseCommand):
    help = "Assign BRMPhotos locations from fuzzy_match slugs in a CSV file"

    def add_arguments(self, parser):
        parser.add_argument("input_csv", help="Path to the fuzzy-match output CSV")
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Report intended changes without updating BRMPhotos",
        )

    def handle(self, *args, **options):
        input_csv = Path(options["input_csv"]).expanduser().resolve()
        if not input_csv.is_file():
            raise CommandError(f"Input CSV not found: {input_csv}")

        assignments = {}
        seen_references = set()
        rows_without_match = 0

        with input_csv.open(encoding="utf-8-sig", newline="") as file:
            reader = csv.DictReader(file)
            if not reader.fieldnames:
                raise CommandError("Input CSV does not contain a header row.")

            headers = {
                (header or "").strip().casefold(): header
                for header in reader.fieldnames
            }
            required_columns = {"reference number", "fuzzy_match"}
            missing_columns = required_columns - headers.keys()
            if missing_columns:
                raise CommandError(
                    "CSV is missing required columns: "
                    + ", ".join(sorted(missing_columns))
                )

            reference_column = headers["reference number"]
            slug_column = headers["fuzzy_match"]
            for row in reader:
                if None in row:
                    raise CommandError(
                        f"CSV row {reader.line_num} has more fields than the header."
                    )
                if row.get(reference_column) is None or row.get(slug_column) is None:
                    raise CommandError(
                        f"CSV row {reader.line_num} has fewer fields than the header."
                    )

                reference_number = (row.get(reference_column) or "").strip()
                if not reference_number:
                    raise CommandError(
                        f"CSV row {reader.line_num} has no Reference Number."
                    )
                if reference_number in seen_references:
                    raise CommandError(
                        f"Duplicate Reference Number {reference_number!r} "
                        f"on CSV row {reader.line_num}."
                    )
                seen_references.add(reference_number)

                slug = (row.get(slug_column) or "").strip()
                if slug:
                    assignments[reference_number] = slug
                else:
                    rows_without_match += 1

        if not assignments:
            self.stdout.write("No non-empty fuzzy_match slugs found; nothing to update.")
            return

        slugs = set(assignments.values())
        location_ids_by_slug = {}
        slug_match_counts = {}
        for slug, location_id in Location.objects.filter(
            slug__in=slugs
        ).order_by("id").values_list("slug", "id"):
            slug_match_counts[slug] = slug_match_counts.get(slug, 0) + 1
            if slug in location_ids_by_slug:
                continue
            location_ids_by_slug[slug] = location_id

        missing_slugs = slugs - location_ids_by_slug.keys()
        if missing_slugs:
            raise CommandError(
                "Could not safely resolve fuzzy_match values; "
                + "unknown slugs: "
                + ", ".join(sorted(missing_slugs)[:10])
                + ". No photo locations were changed."
            )

        for slug in sorted(slug_match_counts):
            match_count = slug_match_counts[slug]
            if match_count > 1:
                self.stdout.write(
                    self.style.WARNING(
                        f"Slug {slug!r} matched {match_count} locations; "
                        f"using the first by ID (location ID "
                        f"{location_ids_by_slug[slug]})."
                    )
                )

        reference_numbers = set(assignments)
        with transaction.atomic():
            photos = list(
                BRMPhotos.objects.filter(
                    reference_number__in=reference_numbers
                ).only("id", "reference_number", "location_id")
            )
            photo_references = {photo.reference_number for photo in photos}
            missing_references = reference_numbers - photo_references

            photos_to_update = []
            for photo in photos:
                location_id = location_ids_by_slug[assignments[photo.reference_number]]
                if photo.location_id != location_id:
                    photo.location_id = location_id
                    photos_to_update.append(photo)

            if not options["dry_run"]:
                BRMPhotos.objects.bulk_update(
                    photos_to_update, ["location"], batch_size=1000
                )

        if options["dry_run"]:
            self.stdout.write(
                f"Dry run: would assign locations to {len(photos_to_update)} "
                "photo records."
            )
        else:
            self.stdout.write(
                self.style.SUCCESS(
                    f"Assigned locations to {len(photos_to_update)} photo records."
                )
            )

        self.stdout.write(
            f"Rows without a fuzzy_match slug left unchanged: {rows_without_match}."
        )
        if missing_references:
            examples = ", ".join(sorted(missing_references)[:10])
            self.stderr.write(
                self.style.WARNING(
                    f"No BRMPhotos records found for {len(missing_references)} "
                    f"matched CSV references (for example: {examples})."
                )
            )
