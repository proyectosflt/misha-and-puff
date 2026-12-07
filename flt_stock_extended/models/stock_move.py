# -*- coding: utf-8 -*-
from collections import defaultdict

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

    # -------------------------------------------------------------------------
    # Devoluciones de despachos: el paquete recupera conos, taras y kg bruto
    # -------------------------------------------------------------------------
    def _action_assign(self, force_qty=False):
        res = super()._action_assign(force_qty=force_qty)
        self._restore_return_package_lines()
        return res

    def _get_returnable_package_lines(self):
        """Líneas del despacho original con paquete y la cantidad que aún se puede devolver de cada una.

        Se descuenta lo que otras devoluciones del mismo movimiento ya llevaron a cada paquete.
        """
        self.ensure_one()
        origin = self.origin_returned_move_id
        origin_lines = origin.move_line_ids.filtered(
            lambda ml: ml.state == 'done' and (ml.package_id or ml.result_package_id)
        ).sorted('id')
        other_returns = (origin.returned_move_ids - self).filtered(lambda m: m.state != 'cancel')
        returned = defaultdict(float)
        for line in other_returns.move_line_ids:
            if line.result_package_id:
                returned[line.result_package_id.id] += line.product_uom_id._compute_quantity(
                    line.quantity, self.product_uom)

        result = []
        for line in origin_lines:
            package = line.result_package_id or line.package_id
            qty = line.product_uom_id._compute_quantity(line.quantity, self.product_uom)
            already = min(returned[package.id], qty)
            returned[package.id] -= already
            result.append((line, qty, qty - already))
        return result

    def _prepare_return_package_line_vals(self, origin_line, origin_qty, qty):
        """Valores de la línea de devolución que reconstruye el paquete despachado."""
        self.ensure_one()
        rounding = self.product_uom.rounding
        full = float_compare(qty, origin_qty, precision_rounding=rounding) == 0
        ratio = qty / origin_qty if origin_qty else 0.0
        package = origin_line.result_package_id or origin_line.package_id
        # Si el paquete ya se volvió a llenar en el almacén con otra mercadería, no se reutiliza
        package_in_use = package.quant_ids.filtered(
            lambda q: q.location_id.usage == 'internal'
            and float_compare(q.quantity, 0.0, precision_rounding=rounding) > 0
        )
        conos = origin_line.cantidad_conos if full else round(origin_line.cantidad_conos * ratio)
        tara_bolsa = origin_line.tara_bolsa or package.package_type_id.base_weight or 0.0
        return {
            'move_id': self.id,
            'picking_id': self.picking_id.id,
            'product_id': self.product_id.id,
            'product_uom_id': self.product_uom.id,
            'company_id': self.company_id.id,
            'location_id': self.location_id.id,
            'location_dest_id': self.location_dest_id.id,
            'lot_id': origin_line.lot_id.id,
            # Si el paquete viajó al cliente se toma de allí; si no, la mercadería vuelve suelta y se reempaca
            'package_id': origin_line.result_package_id.id,
            'result_package_id': False if package_in_use else package.id,
            'quantity': qty,
            'cantidad_conos': conos,
            'cono_id': origin_line.cono_id.id,
            'package_type_id': origin_line.package_type_id.id or package.package_type_id.id,
            'tara_bolsa': tara_bolsa,
            'tara_cono': origin_line.tara_cono,
            'tara_cono_total': tara_bolsa + (origin_line.tara_cono or 0.0) * conos,
            'peso_bruto': origin_line.peso_bruto if full else origin_line.peso_bruto * ratio,
            'peso_neto': origin_line.peso_neto if full else origin_line.peso_neto * ratio,
        }

    def _restore_return_package_lines(self):
        """En una devolución de despacho, arma una línea por paquete con los datos que tenía al salir.

        Odoo crea las líneas de la devolución sin conos ni kg bruto, y si el paquete no viajó al
        cliente las crea sin paquete: al validar, el paquete quedaría sin conos o la mercadería suelta.
        """
        candidates = self.filtered(
            lambda m: m.origin_returned_move_id
            and m.origin_returned_move_id.picking_code == 'outgoing'
            and m.state not in ('done', 'cancel')
            and m._should_bypass_reservation()
        )
        for move in candidates:
            # Ya se reconstruyó o el usuario ya editó las líneas: no se toca
            if move.move_line_ids.filtered(lambda ml: ml.picked or ml.cantidad_conos or ml.peso_bruto):
                continue
            rounding = move.product_uom.rounding
            remaining = move.product_uom_qty
            vals_list = []
            for origin_line, origin_qty, available in move._get_returnable_package_lines():
                if float_compare(remaining, 0.0, precision_rounding=rounding) <= 0:
                    break
                qty = min(available, remaining)
                if float_compare(qty, 0.0, precision_rounding=rounding) <= 0:
                    continue
                vals_list.append(move._prepare_return_package_line_vals(origin_line, origin_qty, qty))
                remaining -= qty
            if not vals_list:
                continue
            # Lo que exceda a los paquetes despachados vuelve en una línea sin paquete
            if float_compare(remaining, 0.0, precision_rounding=rounding) > 0:
                vals_list.append(move._prepare_move_line_vals(quantity=remaining))
            move.move_line_ids.with_context(flt_allow_unlink_applied=True).unlink()
            self.env['stock.move.line'].with_context(skip_package_values_sync=True).create(vals_list)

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

