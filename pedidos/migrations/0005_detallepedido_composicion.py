from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('pedidos', '0004_pedido_listo_en'),
    ]

    operations = [
        migrations.AddField(
            model_name='detallepedido',
            name='composicion',
            field=models.TextField(blank=True, default=''),
        ),
    ]
