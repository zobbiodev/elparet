from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [('goocr_claude', '0002_categorie'), ('core', '0076_alter_ocrmodel_file')]

    operations = [
        migrations.CreateModel(name='Ritaglio', fields=[
            ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('x0', models.FloatField()), ('y0', models.FloatField()), ('x1', models.FloatField()), ('y1', models.FloatField()),
            ('origine', models.CharField(blank=True, max_length=20)),
            ('aggiornato', models.DateTimeField(auto_now=True)),
            ('parte', models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name='+', to='core.documentpart')),
        ]),
        migrations.CreateModel(name='OpzioniProgetto', fields=[
            ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('ritagli', models.BooleanField(default=False)),
            ('strisce', models.BooleanField(default=False)),
            ('progetto', models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name='+', to='core.project')),
        ]),
    ]
