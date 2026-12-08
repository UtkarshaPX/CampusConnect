from django.core.management.base import BaseCommand

from collaboration.models import Skill
from collaboration.services.skill_catalog import SKILL_CATALOG


class Command(BaseCommand):
    help = "Load the canonical skill catalogue (names, categories, aliases) so companies can pick skills."

    def handle(self, *args, **options):
        created = 0
        for name, (category, aliases) in SKILL_CATALOG.items():
            skill, was_created = Skill.objects.get_or_create(name=name)
            skill.category = category
            skill.aliases = ", ".join(aliases)
            skill.save()
            created += 1 if was_created else 0
        self.stdout.write(self.style.SUCCESS(f"{len(SKILL_CATALOG)} skills ready ({created} new)."))
