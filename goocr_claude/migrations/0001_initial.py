from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    initial = True
    dependencies = [('core', '0076_alter_ocrmodel_file')]   # fissa: non legata alle migrazioni future di eScriptorium

    operations = [
        migrations.CreateModel(name='Fonte', fields=[
            ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('archivio', models.CharField(blank=True, max_length=200)),
            ('fondo', models.CharField(blank=True, max_length=200)),
            ('comune', models.CharField(blank=True, max_length=200)),
            ('tipo_registro', models.CharField(blank=True, max_length=100)),
            ('anni', models.CharField(blank=True, max_length=30)),
            ('segnatura', models.CharField(blank=True, max_length=100)),
            ('registro', models.CharField(blank=True, max_length=300)),
            ('pagina', models.IntegerField(blank=True, null=True)),
            ('link', models.CharField(blank=True, max_length=300)),
            ('documento', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to='core.document')),
            ('parte', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to='core.documentpart')),
        ], options={'unique_together': {('parte',)}}),
        migrations.CreateModel(name='Evento', fields=[
            ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('chiave', models.CharField(max_length=200, unique=True)),
            ('tipo', models.CharField(db_index=True, max_length=30)),
            ('origine', models.CharField(max_length=20)),
            ('data', models.DateField(blank=True, null=True)),
            ('data_testo', models.CharField(blank=True, max_length=300)),
            ('anno', models.IntegerField(blank=True, db_index=True, null=True)),
            ('foglio', models.IntegerField(blank=True, null=True)),
            ('numero_atto', models.IntegerField(blank=True, null=True)),
            ('luogo', models.CharField(blank=True, max_length=200)),
            ('avvisi', models.CharField(blank=True, max_length=500)),
            ('righe', models.CharField(blank=True, max_length=300)),
            ('trascrizione', models.CharField(blank=True, max_length=200)),
            ('corretto_a_mano', models.BooleanField(default=False)),
            ('aggiornato', models.DateTimeField(auto_now=True)),
            ('fonte', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='eventi', to='goocr_claude.fonte')),
        ]),
        migrations.CreateModel(name='Persona', fields=[
            ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('cognome', models.CharField(blank=True, db_index=True, max_length=200)),
            ('nomi', models.CharField(blank=True, max_length=300)),
            ('sesso', models.CharField(blank=True, max_length=1)),
            ('eta', models.CharField(blank=True, max_length=50)),
            ('professione', models.CharField(blank=True, max_length=200)),
            ('domicilio', models.CharField(blank=True, max_length=200)),
            ('testo', models.CharField(blank=True, max_length=500)),
            ('evento', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='persone', to='goocr_claude.evento')),
        ]),
        migrations.CreateModel(name='Relazione', fields=[
            ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('ruolo', models.CharField(max_length=50)),
            ('ordine', models.IntegerField(default=1)),
            ('evento', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='relazioni', to='goocr_claude.evento')),
            ('persona', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='relazioni', to='goocr_claude.persona')),
        ]),
    ]
