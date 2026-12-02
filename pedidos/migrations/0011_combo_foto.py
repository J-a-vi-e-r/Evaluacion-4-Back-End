from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('pedidos', '0010_producto_foto')]

    operations = [
        migrations.AddField(
            model_name='combo',
            name='foto',
            field=models.ImageField(blank=True, upload_to='combos/'),
        ),
    ]
