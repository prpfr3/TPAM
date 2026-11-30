from csv import DictReader

from django.core.management import BaseCommand, CommandError
from django.db import transaction

from brmsra.models import BRMPhotos

INPUTFILE = "C:\\Users\\paulf\\OneDrive\\Documents\\Bluebell Railway\\Southern Railway Archive\\2611SRA IM all.csv"
PHOTO_FIELDS = {
    "sort_date": "Sort Date",
    "title": "Title",
    "description": "Description",
    "tags": "Tags",
    "company": "Company",
    "lococlass": "Class",
    "date": "Date",
    "number": "Number",
    "name": "Name",
    "location_name": "Location",
    "train_working": "Train Working",
    "other_information": "OtherInformation",
    "photographer": "Photographer",
    "day_of_week": "Day of Week",
    "holiday": "Holiday",
}

CSV_FIELDS = {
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
}


class Command(BaseCommand):
    help = "Loads or updates BRMSRA photo metadata from a pipe-delimited CSV file"

    def handle(self, *args, **options):
        loaded = 0
        skipped = 0

        with open(INPUTFILE, encoding="utf-8-sig", newline="") as file:
            reader = DictReader(file, delimiter="|")
            missing_fields = CSV_FIELDS - set(reader.fieldnames or ())
            if missing_fields:
                raise CommandError(
                    "CSV is missing required columns: "
                    + ", ".join(sorted(missing_fields))
                )

            with transaction.atomic():
                for row in reader:
                    reference_number = (row.get("Reference Number") or "").strip()
                    if (
                        None in row
                        or any(value is None for value in row.values())
                        or not reference_number.isdigit()
                    ):
                        self.stderr.write(
                            self.style.WARNING(
                                f"Skipping malformed CSV row {reader.line_num}: "
                                "invalid Reference Number or column count."
                            )
                        )
                        skipped += 1
                        continue

                    defaults = {
                        model_field: (row.get(csv_field) or "").strip() or None
                        for model_field, csv_field in PHOTO_FIELDS.items()
                    }
                    BRMPhotos.objects.update_or_create(
                        reference_number=reference_number,
                        defaults=defaults,
                    )
                    loaded += 1

        self.stdout.write(
            self.style.SUCCESS(
                f"Loaded {loaded} photo records; skipped {skipped} malformed rows."
            )
        )
