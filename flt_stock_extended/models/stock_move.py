# -*- coding: utf-8 -*-
from odoo import models, fields, api
from odoo.tools import float_compare, float_is_zero

class StockMove(models.Model):
    _inherit = 'stock.move'

    x_studio_title = fields.Char(related='product_id.product_tmpl_id.product_titulo_id.name', string="Title", readonly=True)
    descripcion = fields.Text(related='product_id.product_tmpl_id.descripcion', string="Descripción", readonly=True)
    x_studio_color_code = fields.Char(related='product_id.product_tmpl_id.product_color_id.codigo', string="Color Code", readonly=True)
    x_studio_color_name = fields.Char(related='product_id.product_tmpl_id.product_color_name', string="Color Name", readonly=True)
    color_family_id = fields.Many2one(related='product_id.product_tmpl_id.color_family_id', string="Familia de Color", readonly=True)
    item_number = fields.Integer(string="Item", compute='_compute_item_number')

    allowed_product_ids = fields.Many2many(
        'product.product',
        compute='_compute_allowed_product_ids',
        string='Productos Permitidos'
    )

    neto_prov = fields.Float(string="Neto prov")
    diferencia_prov = fields.Float(string="Dif prov", compute="_compute_diferencias", store=True)
    diferencia_demanda = fields.Float(string="Dif dem", compute="_compute_diferencias", store=True)

    paquetes = fields.Integer(string="Paquetes", compute="_compute_detailed_metrics", store=True)
    conos = fields.Integer(string="Conos", compute="_compute_detailed_metrics", store=True)
    cantidad_bruto = fields.Float(string="Kg bruto", compute="_compute_detailed_metrics", store=True)
    
    tolerancia_compra = fields.Float(related='purchase_line_id.tolerancia', string="Tolerancia", digits='Stock Weight', default=0.0)
    tolerancia_venta = fields.Float(related='sale_line_id.tolerancia', string="Tolerancia", digits='Stock Weight', default=0.0)

    @api.depends('picking_id', 'picking_id.move_ids_without_package')
    def _compute_item_number(self):
        for move in self:
            if move.picking_id and move.picking_id.move_ids_without_package:
                moves = move.picking_id.move_ids_without_package
                if move in moves:
                    move.item_number = list(moves).index(move) + 1
                else:
                    move.item_number = 0
            else:
                move.item_number = 0

    @api.depends('picking_id', 'picking_id.origin', 'origin')
    def _compute_allowed_product_ids(self):
        """Compute allowed products based on purchase order origin"""
        for move in self:
            # Check if this move is from a purchase order
            origin = move.picking_id and move.picking_id.origin
            
            if origin and origin.startswith('P'):
                # Search for the purchase order
                purchase_order = self.env['purchase.order'].search([('name', '=', origin)], limit=1)
                
                if purchase_order:
                    # Get all product IDs from the purchase order lines
                    product_ids = purchase_order.order_line.mapped('product_id').ids
                    move.allowed_product_ids = [(6, 0, product_ids)]
                else:
                    # If PO not found, allow all products
                    move.allowed_product_ids = [(6, 0, self.env['product.product'].search([]).ids)]
            else:
                # Not from a purchase order, allow all products
                move.allowed_product_ids = [(6, 0, self.env['product.product'].search([]).ids)]

    @api.depends('move_line_ids', 'move_line_ids.cantidad_conos', 'move_line_ids.peso_bruto')
    def _compute_detailed_metrics(self):
        for move in self:
            move.paquetes = len(move.move_line_ids)
            move.conos = sum(move.move_line_ids.mapped('cantidad_conos'))
            move.cantidad_bruto = sum(move.move_line_ids.mapped('peso_bruto'))

    def _tolerancia_venta_aplica(self):
        """Misma regla que la validación del despacho: los pedidos anteriores a la
        fecha de inicio de la tolerancia no tienen límite de exceso."""
        self.ensure_one()
        tolerancia_date = self.product_id.product_tmpl_id.fecha_minima_tolerancia_venta
        sale_date = fields.Date.to_date(self.sale_line_id.order_id.date_order)
        return not (tolerancia_date and sale_date and sale_date < tolerancia_date)

    def _get_estado_tolerancia_venta(self, cantidad):
        """Estado de una cantidad a despachar frente a la demanda y la tolerancia de venta."""
        self.ensure_one()
        rounding = self.product_uom.rounding or 0.001
        diferencia = cantidad - self.product_uom_qty
        if float_compare(diferencia, 0.0, precision_rounding=rounding) < 0:
            return 'falta'
        if float_is_zero(diferencia, precision_rounding=rounding):
            return 'exacto'
        if not self._tolerancia_venta_aplica():
            return 'sin_limite'
        if float_compare(diferencia, self.tolerancia_venta or 0.0, precision_rounding=rounding) <= 0:
            return 'dentro'
        return 'excede'

    def action_open_package_selection(self):
        """Abre la selección masiva de paquetes del despacho."""
        self.ensure_one()
        return self.env['stock.package.dispatch.wizard'].action_open_for_move(self)

    def action_show_details(self):
        action = super().action_show_details()
        # Marca que el detalle se abrió como diálogo de acción (botón Detalles) y no como
        # diálogo de la línea del traslado: la selección de paquetes vuelve distinto en cada caso
        action['context'] = dict(action.get('context') or {}, flt_move_details_action=True)
        return action

    def _action_cancel(self):
        # Al cancelar se permite eliminar las líneas de recepción con paquete aplicado
        return super(StockMove, self.with_context(flt_allow_unlink_applied=True))._action_cancel()

    def _do_unreserve(self):
        return super(StockMove, self.with_context(flt_allow_unlink_applied=True))._do_unreserve()

    @api.depends('quantity', 'neto_prov', 'product_uom_qty')
    def _compute_diferencias(self):
        for move in self:
            move.diferencia_prov = move.quantity - move.neto_prov
            move.diferencia_demanda = move.quantity - move.product_uom_qty

