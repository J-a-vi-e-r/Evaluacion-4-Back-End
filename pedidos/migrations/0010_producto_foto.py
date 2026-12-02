from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('pedidos', '0009_preparacion_demo')]

    operations = [
        migrations.AddField(
            model_name='producto',
            name='foto',
            field=models.ImageField(blank=True, upload_to='productos/'),
        ),
    ]
