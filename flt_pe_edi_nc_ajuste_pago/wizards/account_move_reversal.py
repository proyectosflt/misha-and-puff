# -*- coding: utf-8 -*-
from odoo import _, fields, models
from odoo.exceptions import UserError

from ..models.account_move import (
    REFUND_REASON_PAYMENT_ADJUSTMENT,
    REFUND_REASON_PAYMENT_ADJUSTMENT_LABEL,
)


class AccountMoveReversal(models.TransientModel):
    _inherit = 'account.move.reversal'

    l10n_pe_edi_refund_reason = fields.Selection(
        selection_add=[(REFUND_REASON_PAYMENT_ADJUSTMENT, REFUND_REASON_PAYMENT_ADJUSTMENT_LABEL)],
        ondelete={REFUND_REASON_PAYMENT_ADJUSTMENT: 'set null'},
    )

    def reverse_moves(self, is_modify=False):
        # "Revertir y crear factura" anula la factura completa: no aplica a un ajuste de pago
        if is_modify and self.l10n_pe_edi_refund_reason == REFUND_REASON_PAYMENT_ADJUSTMENT:
            raise UserError(_(
                "El motivo 13 solo corrige el monto pendiente y las fechas de pago, "
                "no anula la factura. Use el botón \"Revertir\"."))
        action = super().reverse_moves(is_modify=is_modify)
        self.new_move_ids._flt_pe_prepare_payment_adjustment()
        return action
