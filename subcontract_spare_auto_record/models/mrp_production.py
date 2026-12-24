# -*- coding: utf-8 -*-
from odoo import Command, fields, models
from odoo.tools import float_compare


class MrpProduction(models.Model):
    _inherit = 'mrp.production'

    subcontract_resupply_group_id = fields.Many2one(
        'procurement.group',
        string='Grupo de reabastecimiento',
        readonly=True,
        help='Grupo de la orden de compra, compartido por todas sus subcontrataciones '
             'para enviar la materia prima en un solo traslado.',
    )

    def _auto_record_subcontracting(self):
        """Do what the 'Registrar producción' wizard does, for the full ordered quantity.

        Skipped (left for manual registration) when the finished product or any component
        is tracked by lot/serial, since those need user input.
        """
        for production in self:
            if production.state in ('draft', 'done', 'cancel'):
                continue
            if production.subcontracting_has_been_recorded:
                continue
            if production.product_tracking != 'none':
                continue
            if any(m.product_id.tracking != 'none' for m in production.move_raw_ids):
                continue
            production.qty_producing = production.product_qty
            production._set_qty_producing()
            production.move_raw_ids.filtered(lambda m: m.quantity).picked = True
            production.subcontracting_record_component()

    def _action_cancel(self):
        productions = self.sudo().filtered('subcontract_resupply_group_id')
        resupply_pickings = productions.move_raw_ids.move_orig_ids.picking_id
        productions._release_shared_resupply()
        res = super()._action_cancel()
        # El traslado usa el grupo de la compra, así que el estándar ya no lo encuentra:
        # se cancela aquí cuando no queda ninguna orden vigente que lo necesite.
        resupply_pickings.filtered(
            lambda p: p.state not in ('done', 'cancel')
            and not p._get_active_resupplied_productions()
        ).action_cancel()
        return res

    def _release_shared_resupply(self):
        """Retira del traslado compartido solo la materia prima de las órdenes que se cancelan.

        El estándar cancela el traslado completo, lo que dejaría sin materia prima
        a las demás líneas de la compra.
        """
        raw_moves = self.move_raw_ids.filtered(lambda m: m.state not in ('done', 'cancel'))
        for raw_move in raw_moves:
            resupply_moves = raw_move.move_orig_ids.filtered(
                lambda m: m.state not in ('done', 'cancel')
                and m.picking_id._get_active_resupplied_productions() - self)
            if not resupply_moves:
                continue
            to_remove = self.env['stock.rule']._get_subcontract_spare_qty(
                raw_move.product_uom_qty, raw_move.product_uom)
            raw_move.write({'move_orig_ids': [Command.unlink(m.id) for m in resupply_moves]})
            for move in resupply_moves:
                rounding = move.product_uom.rounding
                qty = raw_move.product_uom._compute_quantity(to_remove, move.product_uom)
                removed = min(qty, move.product_uom_qty)
                to_remove -= move.product_uom._compute_quantity(removed, raw_move.product_uom)
                if not move.move_dest_ids or float_compare(
                        move.product_uom_qty, removed, precision_rounding=rounding) <= 0:
                    # Sin propagar, para no cancelar las órdenes que siguen vigentes.
                    move._clean_merged()
                    move._action_cancel()
                    continue
                was_reserved = move.state in ('assigned', 'partially_available')
                move.product_uom_qty -= removed
                if was_reserved:
                    move._action_assign()
