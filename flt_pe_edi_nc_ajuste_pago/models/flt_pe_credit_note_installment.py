# -*- coding: utf-8 -*-
from odoo import fields, models


class FltPeCreditNoteInstallment(models.Model):
    """Cuota corregida que declara una nota de crédito con motivo 13."""
    _name = 'flt.pe.credit.note.installment'
    _description = 'Cuota de nota de crédito por ajuste de pago'
    _order = 'date_due, id'

    move_id = fields.Many2one(
        'account.move',
        string="Nota de crédito",
        required=True,
        ondelete='cascade',
        index=True,
    )
    date_due = fields.Date(string="Fecha de vencimiento", required=True)
    amount = fields.Monetary(string="Monto", required=True, currency_field='currency_id')
    currency_id = fields.Many2one(related='move_id.currency_id', store=True)
    company_id = fields.Many2one(related='move_id.company_id', store=True)
