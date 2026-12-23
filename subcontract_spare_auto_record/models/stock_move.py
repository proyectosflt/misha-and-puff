# -*- coding: utf-8 -*-
from odoo import models


class StockMove(models.Model):
    _inherit = 'stock.move'

    def _action_confirm(self, merge=True, merge_into=False):
        moves = super()._action_confirm(merge=merge, merge_into=merge_into)
        if not self.env.context.get('skip_subcontract_auto_record'):
            subcontract_moves = moves.filtered(
                lambda m: m.is_subcontract and m.state not in ('done', 'cancel'))
            if subcontract_moves:
                subcontract_moves.move_orig_ids.production_id._auto_record_subcontracting()
        return moves

    def _is_subcontract_resupply(self):
        """Indica si alguno de los movimientos envía componentes a una subcontratación agrupada por compra."""
        return bool(self.move_dest_ids.raw_material_production_id.subcontract_resupply_group_id)

    def _prepare_merge_moves_distinct_fields(self):
        distinct_fields = super()._prepare_merge_moves_distinct_fields()
        # Las líneas de la compra pueden tener fechas distintas; eso no debe separar la materia prima.
        if self._is_subcontract_resupply():
            distinct_fields = [f for f in distinct_fields if f not in ('date', 'date_deadline')]
        return distinct_fields

    def _merge_moves_fields(self):
        vals = super()._merge_moves_fields()
        if self._is_subcontract_resupply():
            # La materia prima debe salir a tiempo para la línea más urgente.
            deadlines = [d for d in self.mapped('date_deadline') if d]
            if deadlines:
                vals['date_deadline'] = min(deadlines)
        return vals
