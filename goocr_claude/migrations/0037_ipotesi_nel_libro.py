from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('goocr_claude', '0036_revisione_libro'),
    ]

    operations = [
        migrations.AddField('ipotesi', 'altre', models.ManyToManyField(blank=True, related_name='ipotesi_altre', to='goocr_claude.personaalbero')),
        migrations.AddField('ipotesi', 'contro', models.TextField(blank=True, default=''), preserve_default=False),
        migrations.AddField('ipotesi', 'decide', models.TextField(blank=True, default=''), preserve_default=False),
        migrations.AddField('ipotesi', 'forza', models.CharField(blank=True, default='', max_length=10), preserve_default=False),
        migrations.AddField('ipotesi', 'nel_libro', models.BooleanField(null=True)),
        migrations.AddField('ipotesi', 'ordine', models.PositiveSmallIntegerField(default=0)),
    ]
