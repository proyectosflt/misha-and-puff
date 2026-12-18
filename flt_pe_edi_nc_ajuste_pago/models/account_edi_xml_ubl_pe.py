# -*- coding: utf-8 -*-
from odoo import models


class AccountEdiXmlUBLPE(models.AbstractModel):
    _inherit = 'account.edi.xml.ubl_pe'

    def _get_invoice_payment_terms_vals_list(self, invoice):
        # EXTENDS l10n_pe_edi: el nativo no emite cac:PaymentTerms en notas de crédito.
        # Con el motivo 13, SUNAT exige la forma de pago "Credito" con el monto neto
        # pendiente y una cac:PaymentTerms por cada cuota con su fecha de vencimiento.
        vals_list = super()._get_invoice_payment_terms_vals_list(invoice)
        if not invoice.flt_pe_is_payment_adjustment or not invoice.flt_pe_installment_ids:
            return vals_list

        currency = invoice.currency_id
        installments = invoice.flt_pe_installment_ids.sorted(lambda i: (i.date_due, i.id))
        vals_list.append({
            'id': 'FormaPago',
            'payment_means_id': 'Credito',
            'currency_name': currency.name,
            'currency_dp': currency.decimal_places,
            'amount': sum(installments.mapped('amount')),
        })
        for index, installment in enumerate(installments, start=1):
            vals_list.append({
                'id': 'FormaPago',
                'payment_means_id': f'Cuota{index:03d}',
                'currency_name': currency.name,
                'currency_dp': currency.decimal_places,
                'amount': installment.amount,
                'payment_due_date': installment.date_due,
            })
        return vals_list
