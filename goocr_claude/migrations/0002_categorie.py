from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [('goocr_claude', '0001_initial'), ('core', '0076_alter_ocrmodel_file')]

    operations = [
        migrations.AddField('fonte', 'tipo_documento', models.CharField(blank=True, max_length=50)),
        migrations.AddField('fonte', 'forma', models.CharField(blank=True, max_length=20)),
        migrations.AddField('fonte', 'periodo', models.CharField(blank=True, max_length=50)),
        migrations.AddField('fonte', 'tipo_pagina', models.CharField(blank=True, max_length=50)),
        migrations.CreateModel(name='PaginaAuto', fields=[
            ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('tipo', models.CharField(max_length=50)),
            ('aggiornato', models.DateTimeField(auto_now=True)),
            ('parte', models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name='+', to='core.documentpart')),
        ]),
    ]
