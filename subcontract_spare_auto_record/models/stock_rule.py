# -*- coding: utf-8 -*-
from odoo import api, models
from odoo.tools import float_round


class StockRule(models.Model):
    _inherit = 'stock.rule'

    def _get_stock_move_values(self, product_id, product_qty, product_uom, location_dest_id,
                               name, origin, company_id, values):
        move_values = super()._get_stock_move_values(
            product_id, product_qty, product_uom, location_dest_id, name, origin, company_id, values)

        # Only the resupply move that directly feeds the raw move of a subcontracting MO
        # gets the extra quantity (so multi-step resupply routes don't compound the factor).
        dest_moves = values.get('move_dest_ids')
        if dest_moves and hasattr(dest_moves, 'raw_material_production_id'):
            productions = dest_moves.raw_material_production_id
            if productions and all(p.bom_id.type == 'subcontract' for p in productions):
                if move_values.get('product_uom_qty'):
                    move_values['product_uom_qty'] = self._get_subcontract_spare_qty(
                        move_values['product_uom_qty'], product_uom)
                # Mismo grupo para todas las líneas de la compra -> un solo traslado de reabastecimiento.
                resupply_group = productions.subcontract_resupply_group_id
                if len(resupply_group) == 1:
                    move_values['group_id'] = resupply_group.id
        return move_values

    @api.model
    def _get_subcontract_spare_qty(self, qty, uom):
        """Cantidad a enviar al subcontratista, incluyendo el porcentaje extra."""
        factor = float(self.env['ir.config_parameter'].sudo().get_param(
            'subcontract_spare_auto_record.spare_factor', 1.05))
        if not factor or factor == 1.0:
            return qty
        return float_round(qty * factor, precision_rounding=uom.rounding, rounding_method='UP')
