# -*- coding: utf-8 -*-
from odoo import _, api, fields, models


class StockPicking(models.Model):
    _inherit = 'stock.picking'

    subcontract_return_origin_id = fields.Many2one(
        'stock.picking',
        string='Reception',
        copy=False,
        readonly=True,
        index='btree_not_null',
        help="Reception that triggered the creation of this unused-components return.",
    )
    subcontract_return_ids = fields.One2many(
        'stock.picking',
        'subcontract_return_origin_id',
        string='Unused Component Returns',
    )
    subcontract_return_count = fields.Integer(
        string='Unused Component Returns',
        compute='_compute_subcontract_return_count',
    )

    subcontract_return_po_id = fields.Many2one(
        'purchase.order',
        string='Subcontract Return of',
        copy=False,
        readonly=True,
        index='btree_not_null',
        help="Purchase order whose unused subcontracting components this transfer returns.",
    )

    @api.depends('subcontract_return_ids')
    def _compute_subcontract_return_count(self):
        for picking in self:
            picking.subcontract_return_count = len(picking.subcontract_return_ids)

    def action_view_subcontract_returns(self):
        self.ensure_one()
        action = {
            'type': 'ir.actions.act_window',
            'name': _('Unused Component Returns'),
            'res_model': 'stock.picking',
            'view_mode': 'list,form',
            'domain': [('id', 'in', self.subcontract_return_ids.ids)],
            'context': {'create': False},
        }
        if len(self.subcontract_return_ids) == 1:
            action.update({
                'view_mode': 'form',
                'res_id': self.subcontract_return_ids.id,
            })
        return action

    def _prepare_subcontract_mo_vals(self, subcontract_move, bom):
        vals = super()._prepare_subcontract_mo_vals(subcontract_move, bom)
        order = subcontract_move.purchase_line_id.order_id
        if order.group_id:
            vals['subcontract_resupply_group_id'] = order.group_id.id
        return vals

    def _is_subcontract_unused_return(self):
        """Indica si es un retorno de sobrante (o la entrega pendiente de uno)."""
        picking = self
        while picking and not picking.subcontract_return_po_id:
            picking = picking.backorder_id
        return bool(picking)

    def _check_entire_pack(self):
        # El sobrante vuelve suelto: el paquete original ya se abrió en el taller.
        returns = self.filtered(lambda picking: picking._is_subcontract_unused_return())
        return super(StockPicking, self - returns)._check_entire_pack()

    def _get_active_resupplied_productions(self):
        """Subcontrataciones no canceladas que reciben materia prima de estos traslados."""
        return self.move_ids.move_dest_ids.raw_material_production_id.filtered(
            lambda production: production.state != 'cancel')

    def _action_done(self):
        res = super()._action_done()
        receipts = self.filtered(
            lambda picking: picking.picking_type_code == 'incoming' and picking.state == 'done'
        )
        for receipt in receipts:
            orders = receipt.move_ids.purchase_line_id.order_id
            if orders:
                orders._create_subcontract_unused_components_return(last_receipt=receipt)
        return res
