import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0076_alter_ocrmodel_file'),
        ('goocr_claude', '0038_fascicoli'),
    ]

    operations = [
        migrations.CreateModel(
            name='FoglioDoppio',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('gruppo', models.IntegerField(db_index=True)),
                ('punti', models.IntegerField(default=0)),
                ('creato', models.DateTimeField(auto_now_add=True)),
                ('parte', models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name='+', to='core.documentpart')),
            ],
        ),
    ]
