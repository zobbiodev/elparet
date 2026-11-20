from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('goocr_claude', '0024_titoli_esempi')]
    operations = [migrations.AddField(model_name='evento', name='autore', field=models.CharField(blank=True, max_length=100))]
