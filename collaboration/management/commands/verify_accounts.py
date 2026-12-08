"""Verify company / college accounts from the command line (handy for demos).

    python manage.py verify_accounts --all
    python manage.py verify_accounts --email hr@acme.com
"""
from django.core.management.base import BaseCommand, CommandError

from collaboration.models import UserProfile
from collaboration.services.notify import audit


class Command(BaseCommand):
    help = "Mark company/college accounts as verified."

    def add_arguments(self, parser):
        parser.add_argument("--all", action="store_true", help="Verify every pending company/college account")
        parser.add_argument("--email", help="Verify the account with this e-mail address")

    def handle(self, *args, **options):
        profiles = UserProfile.objects.filter(role__in=["industry", "college"], is_verified=False)
        if options["email"]:
            profiles = [p for p in profiles if p.user.email.lower() == options["email"].strip().lower()]
        elif not options["all"]:
            raise CommandError("Use --all or --email <address>.")
        count = 0
        for profile in profiles:
            profile.is_verified = True
            profile.save(update_fields=["is_verified"])
            audit(None, "account_verified", f"user:{profile.user_id}", f"{profile.organization} (command line)")
            count += 1
        self.stdout.write(self.style.SUCCESS(f"{count} account(s) verified."))
