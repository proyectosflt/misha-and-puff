# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools.misc import format_amount, format_date

# Código 13 del catálogo N.° 09 de SUNAT
REFUND_REASON_PAYMENT_ADJUSTMENT = '13'
REFUND_REASON_PAYMENT_ADJUSTMENT_LABEL = 'Corrección del monto neto pendiente de pago y/o fechas de vencimiento'


class AccountMove(models.Model):
    _inherit = 'account.move'

    l10n_pe_edi_refund_reason = fields.Selection(
        selection_add=[(REFUND_REASON_PAYMENT_ADJUSTMENT, REFUND_REASON_PAYMENT_ADJUSTMENT_LABEL)],
        ondelete={REFUND_REASON_PAYMENT_ADJUSTMENT: 'set null'},
    )
    flt_pe_installment_ids = fields.One2many(
        'flt.pe.credit.note.installment',
        'move_id',
        string="Cuotas corregidas",
        copy=False,
    )
    flt_pe_installment_total = fields.Monetary(
        string="Monto neto pendiente de pago",
        compute='_compute_flt_pe_installment_total',
        currency_field='currency_id',
    )
    flt_pe_is_payment_adjustment = fields.Boolean(
        string="Es NC por ajuste de pago",
        compute='_compute_flt_pe_is_payment_adjustment',
    )

    @api.depends('flt_pe_installment_ids.amount')
    def _compute_flt_pe_installment_total(self):
        for move in self:
            move.flt_pe_installment_total = sum(move.flt_pe_installment_ids.mapped('amount'))

    @api.depends('move_type', 'l10n_pe_edi_refund_reason')
    def _compute_flt_pe_is_payment_adjustment(self):
        for move in self:
            move.flt_pe_is_payment_adjustment = (
                move.move_type == 'out_refund'
                and move.l10n_pe_edi_refund_reason == REFUND_REASON_PAYMENT_ADJUSTMENT
            )

    # -------------------------------------------------------------------------
    # Preparación de la nota de crédito
    # -------------------------------------------------------------------------

    def _flt_pe_get_origin_installment_vals(self):
        """Cuotas que la factura original declaró a SUNAT, como punto de partida.

        Replica el cálculo nativo de l10n_pe_edi: una cuota por cada línea por
        cobrar, ordenadas por vencimiento, y a la primera se le resta la
        detracción, porque el monto neto pendiente no incluye la detracción.
        """
        self.ensure_one()
        origin = self.reversed_entry_id
        if not origin:
            return []
        spot = origin._l10n_pe_edi_get_spot()
        spot_amount = 0.0
        if spot:
            if origin.currency_id == origin.company_id.currency_id:
                spot_amount = spot.get('amount') or 0.0
            else:
                spot_amount = spot.get('spot_amount') or 0.0
        receivable_lines = origin.line_ids.filtered(
            lambda l: l.account_type == 'asset_receivable'
        ).sorted('date_maturity')
        vals_list = []
        for index, line in enumerate(receivable_lines):
            amount = abs(line.amount_currency)
            if index == 0:
                amount -= spot_amount
            vals_list.append({
                'date_due': line.date_maturity or origin.invoice_date_due,
                'amount': origin.currency_id.round(amount),
            })
        return vals_list

    def _flt_pe_prepare_payment_adjustment(self):
        """Deja la nota de crédito en importe cero y precarga las cuotas."""
        for move in self.filtered(lambda m: m.state == 'draft' and m.flt_pe_is_payment_adjustment):
            product_lines = move.invoice_line_ids.filtered(lambda l: l.display_type == 'product')
            product_lines.write({'price_unit': 0.0, 'discount': 0.0})
            if not move.flt_pe_installment_ids:
                move.flt_pe_installment_ids = [
                    fields.Command.create(vals) for vals in move._flt_pe_get_origin_installment_vals()
                ]

    def action_flt_pe_load_origin_installments(self):
        """Botón: vuelve a cargar las cuotas desde la factura original."""
        for move in self:
            if move.state != 'draft':
                raise UserError(_("Solo se pueden recargar las cuotas en una nota de crédito en borrador."))
            if not move.reversed_entry_id:
                raise UserError(_("La nota de crédito %s no tiene una factura de origen.", move.display_name))
            move.flt_pe_installment_ids = [fields.Command.clear()] + [
                fields.Command.create(vals) for vals in move._flt_pe_get_origin_installment_vals()
            ]

    # -------------------------------------------------------------------------
    # Validaciones de SUNAT para el motivo 13
    # -------------------------------------------------------------------------

    def _flt_pe_check_payment_adjustment(self):
        for move in self.filtered('flt_pe_is_payment_adjustment'):
            origin = move.reversed_entry_id
            name = move.display_name
            if not origin:
                raise UserError(_(
                    "La nota de crédito %s con motivo 13 debe referenciar la factura que corrige.", name))
            if origin.l10n_latam_document_type_id.code != '01':
                raise UserError(_(
                    "El motivo 13 solo se puede usar para corregir facturas. "
                    "El documento %(origin)s no es una factura.", origin=origin.display_name))
            # SUNAT rechaza con el error 3260 si la factura se emitió al contado
            if origin._l10n_pe_edi_get_payment_means() != 'Credito':
                raise UserError(_(
                    "SUNAT solo acepta el motivo 13 para facturas emitidas al crédito, y la factura "
                    "%(origin)s se emitió al contado (su fecha de vencimiento es igual a la fecha de emisión). "
                    "Para corregirla, anúlela con una nota de crédito motivo 01 y emita una nueva factura "
                    "con la fecha de vencimiento correcta.", origin=origin.display_name))
            if not move.currency_id.is_zero(move.amount_total):
                raise UserError(_(
                    "La nota de crédito %s con motivo 13 debe tener importe total cero: "
                    "solo corrige el monto pendiente y las fechas de pago, no los valores de la factura. "
                    "Deje en cero el precio de todas las líneas.", name))
            if not move.flt_pe_installment_ids:
                raise UserError(_(
                    "Ingrese al menos una cuota (fecha de vencimiento y monto) en la pestaña "
                    "\"Cuotas corregidas\" de la nota de crédito %s.", name))
            for installment in move.flt_pe_installment_ids:
                if move.currency_id.compare_amounts(installment.amount, 0.0) <= 0:
                    raise UserError(_(
                        "Cada cuota de la nota de crédito %s debe tener un monto mayor a cero.", name))
                if origin.invoice_date and installment.date_due <= origin.invoice_date:
                    raise UserError(_(
                        "La fecha de vencimiento de cada cuota (%(date)s) debe ser posterior a la fecha "
                        "de emisión de la factura %(origin)s (%(origin_date)s).",
                        date=format_date(self.env, installment.date_due),
                        origin=origin.display_name,
                        origin_date=format_date(self.env, origin.invoice_date),
                    ))
            if move.currency_id.compare_amounts(move.flt_pe_installment_total, abs(origin.amount_total)) > 0:
                raise UserError(_(
                    "El monto neto pendiente de pago (%(total)s) no puede ser mayor al importe total "
                    "de la factura %(origin)s (%(origin_total)s).",
                    total=format_amount(self.env, move.flt_pe_installment_total, move.currency_id),
                    origin=origin.display_name,
                    origin_total=format_amount(self.env, abs(origin.amount_total), origin.currency_id),
                ))

    def _post(self, soft=True):
        self._flt_pe_check_payment_adjustment()
        return super()._post(soft=soft)
