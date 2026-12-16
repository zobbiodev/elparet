from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('goocr_claude', '0035_proprieta_stato_mh'),
    ]

    operations = [
        migrations.CreateModel(
            name='RevisioneLibro',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('sid', models.CharField(db_index=True, max_length=80)),
                ('cognome', models.CharField(max_length=100)),
                ('numero', models.PositiveIntegerField()),
                ('data', models.DateTimeField(auto_now_add=True)),
                ('uscita', models.CharField(max_length=10)),
                ('nota', models.CharField(blank=True, max_length=300)),
                ('opzioni', models.JSONField(blank=True, default=dict)),
                ('persone', models.PositiveIntegerField(default=0)),
                ('famiglie', models.PositiveIntegerField(default=0)),
                ('atti', models.PositiveIntegerField(default=0)),
                ('impronta', models.CharField(max_length=64)),
                ('pdf_impronta', models.CharField(blank=True, max_length=64)),
                ('autore', models.CharField(blank=True, max_length=150)),
            ],
            options={'ordering': ['sid', 'numero']},
        ),
        migrations.AddConstraint(
            model_name='revisionelibro',
            constraint=models.UniqueConstraint(fields=('sid', 'numero'), name='revisione_libro_unica'),
        ),
    ]
