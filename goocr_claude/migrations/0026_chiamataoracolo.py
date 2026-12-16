from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('goocr_claude', '0025_evento_autore')]
    operations = [migrations.CreateModel(
        name='ChiamataOracolo',
        fields=[
            ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('quando', models.DateTimeField(auto_now_add=True, db_index=True)),
            ('funzione', models.CharField(max_length=20)),
            ('profilo', models.CharField(max_length=10)),
            ('modello', models.CharField(max_length=80)),
            ('parte', models.IntegerField(blank=True, null=True)),
            ('token_ingresso', models.IntegerField(default=0)),
            ('token_uscita', models.IntegerField(default=0)),
            ('token_ragionamento', models.IntegerField(default=0)),
            ('costo_eur', models.DecimalField(decimal_places=5, default=0, max_digits=10)),
            ('secondi', models.FloatField(default=0)),
            ('esito', models.CharField(max_length=20)),
            ('errore', models.CharField(blank=True, max_length=500)),
        ])]
