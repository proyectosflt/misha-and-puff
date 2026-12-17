# -*- coding: utf-8 -*-
{
    'name': 'Nota de crédito: ajuste de montos y/o fechas de pago (motivo 13)',
    'summary': 'Agrega el motivo 13 del catálogo 09 de SUNAT a las notas de crédito electrónicas',
    'description': """
Nota de crédito electrónica por ajuste de montos y/o fechas de pago
==================================================================

Agrega el código 13 del catálogo N.° 09 de SUNAT ("Corrección del monto neto
pendiente de pago y/o la(s) fecha(s) de vencimiento del pago único o de las
cuotas y/o los montos correspondientes a cada cuota"), que el módulo nativo
l10n_pe_edi no incluye.

- Agrega el motivo 13 en el asistente de rectificación y en la factura.
- La nota de crédito se genera con importe cero y con una tabla de cuotas
  (fecha de vencimiento y monto) precargada desde la factura original.
- El XML incluye la forma de pago "Credito" con el monto neto pendiente y cada
  cuota (Cuota001, Cuota002, ...) con su fecha de vencimiento.
- Valida las reglas de SUNAT para este motivo antes de publicar.
""",
    'version': '18.0.1.0.0',
    'category': 'Accounting/Localizations/EDI',
    'author': 'Samuel Gomez - FLT',
    'license': 'LGPL-3',
    'depends': ['l10n_pe_edi'],
    'data': [
        'security/ir.model.access.csv',
        'views/account_move_views.xml',
    ],
    'installable': True,
    'application': False,
    'auto_install': False,
}
