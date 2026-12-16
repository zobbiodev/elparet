from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [('goocr_claude', '0003_ritagli'), ('core', '0076_alter_ocrmodel_file')]

    operations = [
        migrations.CreateModel(name='Interesse', fields=[
            ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('livello_auto', models.IntegerField(default=0)),
            ('motivo_auto', models.TextField(blank=True)),
            ('eventi', models.IntegerField(default=0)),
            ('manuale', models.CharField(blank=True, max_length=2)),
            ('nota', models.TextField(blank=True)),
            ('utente', models.CharField(blank=True, max_length=150)),
            ('aggiornato', models.DateTimeField(auto_now=True)),
            ('parte', models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name='+', to='core.documentpart')),
        ]),
        migrations.CreateModel(name='InteresseEvento', fields=[
            ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('chiave', models.CharField(db_index=True, max_length=200)),
            ('parte_id', models.IntegerField(blank=True, null=True)),
            ('livello', models.IntegerField(default=0)),
            ('punti', models.IntegerField(default=0)),
            ('motivo', models.CharField(blank=True, max_length=500)),
            ('persona', models.CharField(blank=True, max_length=40)),
        ]),
    ]
