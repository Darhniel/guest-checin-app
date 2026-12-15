"""Drop the retired ``capabilities.undo`` recipe flag.

``undo`` was never wired to an endpoint and is no longer part of the recipe
contract. Recipes seeded by ``0011_organizer_hub`` carried it; this migration
removes the dead key from stored organizer recipes.
"""

from django.db import migrations


def remove_undo_flag(apps, schema_editor):
    Organizer = apps.get_model('accreditation', 'Organizer')
    for organizer in Organizer.objects.all():
        recipe = organizer.recipe or {}
        capabilities = recipe.get('capabilities')
        if not isinstance(capabilities, dict) or 'undo' not in capabilities:
            continue
        capabilities = dict(capabilities)
        capabilities.pop('undo', None)
        recipe = dict(recipe)
        recipe['capabilities'] = capabilities
        organizer.recipe = recipe
        organizer.save(update_fields=['recipe'])


class Migration(migrations.Migration):

    dependencies = [
        ('accreditation', '0011_organizer_hub'),
    ]

    operations = [
        migrations.RunPython(remove_undo_flag, migrations.RunPython.noop),
    ]
