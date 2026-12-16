
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0076_alter_ocrmodel_file'),
        ('goocr_claude', '0037_ipotesi_nel_libro'),
    ]

    operations = [
        migrations.CreateModel(
            name='StatoCarta',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('chiave', models.CharField(max_length=200, unique=True)),
                ('stato', models.CharField(db_index=True, max_length=30)),
                ('motivo', models.TextField(blank=True)),
                ('autore', models.CharField(blank=True, max_length=100)),
                ('impronta', models.CharField(blank=True, max_length=200)),
                ('storico', models.JSONField(default=list)),
                ('creato', models.DateTimeField(auto_now_add=True)),
                ('aggiornato', models.DateTimeField(auto_now=True)),
            ],
        ),
        migrations.CreateModel(
            name='Fascicolo',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('chiave', models.CharField(max_length=40, unique=True)),
                ('da_pagina', models.IntegerField()),
                ('a_pagina', models.IntegerField()),
                ('comune', models.CharField(blank=True, max_length=200)),
                ('anno', models.IntegerField(blank=True, db_index=True, null=True)),
                ('sposo_cognome', models.CharField(blank=True, max_length=200)),
                ('sposo_nomi', models.CharField(blank=True, max_length=300)),
                ('sposa_cognome', models.CharField(blank=True, max_length=200)),
                ('sposa_nomi', models.CharField(blank=True, max_length=300)),
                ('persone', models.JSONField(default=dict)),
                ('certezza', models.CharField(max_length=10)),
                ('motivo', models.CharField(blank=True, max_length=300)),
                ('matrimonio_certezza', models.CharField(blank=True, max_length=10)),
                ('altri_eventi', models.JSONField(default=list)),
                ('non_lette', models.JSONField(default=list)),
                ('senza_carte', models.JSONField(default=list)),
                ('aggiornato', models.DateTimeField(auto_now=True)),
                ('documento', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='+', to='core.document')),
                ('matrimonio', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='fascicoli', to='goocr_claude.evento')),
            ],
        ),
        migrations.CreateModel(
            name='Carta',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('certezza', models.CharField(blank=True, max_length=10)),
                ('motivo', models.CharField(blank=True, max_length=300)),
                ('tipo', models.CharField(blank=True, db_index=True, max_length=20)),
                ('chi', models.CharField(blank=True, max_length=60)),
                ('ruoli', models.JSONField(default=dict)),
                ('luogo', models.CharField(blank=True, max_length=200)),
                ('luogo_norm', models.CharField(blank=True, db_index=True, max_length=200)),
                ('fuori_comune', models.BooleanField(null=True)),
                ('aggiornato', models.DateTimeField(auto_now=True)),
                ('evento', models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name='carta', to='goocr_claude.evento')),
                ('fascicolo', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='carte', to='goocr_claude.fascicolo')),
            ],
        ),
    ]
