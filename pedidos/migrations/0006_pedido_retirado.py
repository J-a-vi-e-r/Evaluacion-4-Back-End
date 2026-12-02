from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('pedidos', '0005_detallepedido_composicion'),
    ]

    operations = [
        migrations.AlterField(
            model_name='pedido',
            name='estado',
            field=models.CharField(choices=[('en_cocina', 'En cocina'),
                ('en_preparacion', 'En preparación'), ('listo', 'Listo para retirar'),
                ('retirado', 'Retirado')], default='en_cocina', max_length=20),
        ),
    ]
