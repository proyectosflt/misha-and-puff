# -*- coding: utf-8 -*-
from odoo import api, models, fields
from markupsafe import Markup
from odoo.exceptions import UserError


class StockMoveLine(models.Model):
    _inherit = 'stock.move.line'

    _PACKAGE_APPLICATION_MOVE_NAME = "Relizado sin validar recepción"

    cantidad_conos = fields.Integer(string="Conos")
    cono_id = fields.Many2one('tipo.cono', string='Tipo de Cono')
    package_type_id = fields.Many2one('stock.package.type', string='Tipo de bolsa')
    picking_type_code = fields.Selection(related='picking_type_id.code')
    tara_bolsa = fields.Float(string="Tara bolsa", compute='_compute_tara_bolsa', store=True, readonly=False, digits='Stock Weight')
    tara_cono = fields.Float(string="Tara cono", compute='_compute_tara_cono', store=True, readonly=False, digits='Stock Weight')
    tara_cono_total = fields.Float(string="Tara total", compute='_compute_tara_cono_total', store=True, readonly=False, digits='Stock Weight')
    peso_bruto = fields.Float(string="Kg bruto", digits='Stock Weight')
    peso_neto = fields.Float(string="Neto", compute='_compute_peso_neto', inverse='_inverse_peso_neto', store=True, readonly=False, digits='Stock Weight')
    # Paquete creado con Aplicar en una recepción sin validar (aún no revertido)
    package_applied = fields.Boolean(string="Paquete aplicado", compute='_compute_package_applied')
    result_package_archived = fields.Boolean(string="Archivado", compute='_compute_result_package_archived')

    @api.depends('result_package_id', 'state')
    def _compute_package_applied(self):
        self.package_applied = False
        lines = self.filtered(
            lambda l: l.picking_type_code == 'incoming' and l.result_package_id
            and l.picking_id and l.state not in ('done', 'cancel')
        )
        applied = set()
        for picking in lines.picking_id:
            for move in picking._get_package_application_moves():
                for package in move.move_line_ids.result_package_id:
                    applied.add((picking.id, package.id))
        for line in lines:
            line.package_applied = (line.picking_id.id, line.result_package_id.id) in applied

    @api.depends('result_package_id.active')
    def _compute_result_package_archived(self):
        for line in self:
            line.result_package_archived = bool(line.result_package_id) and not line.result_package_id.active

    def action_archive_package(self):
        """Archiva el paquete creado en la línea de recepción.

        Antes de validar deshace el Aplicar: revierte su movimiento, quita el paquete de la línea
        (que vuelve a ser editable) y anula el paquete. Con la recepción validada es un archivado
        normal, que se puede revertir.
        """
        for line in self:
            package = line.result_package_id
            if line.picking_type_code != 'incoming' or not package:
                raise UserError("La línea no tiene un paquete creado.")
            if not package.active:
                raise UserError("El paquete %s ya está archivado." % package.name)
            if line.state == 'done':
                package._archive_packages(save_content=True)
                line.picking_id.message_post(body=Markup(
                    "<p>Se archivó el paquete <b>%s</b>.</p>") % package.name)
                continue
            if not line.package_applied:
                raise UserError(
                    "El paquete %s no se creó con Aplicar en esta recepción: no se puede archivar desde aquí."
                    % package.name)
            line.picking_id._reverse_package_application_moves(packages=package)
            super(StockMoveLine, line).write({'result_package_id': False})
            package.with_context(flt_archive_from_line=True)._archive_packages(save_content=False)
            line.picking_id.message_post(body=Markup(
                "<p>Se anuló el paquete <b>%s</b> de la línea de recepción; la línea quedó disponible "
                "para volver a aplicarse.</p>") % package.name)
        return self._reopen_move_details()

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        if not self.env.context.get('skip_package_values_sync'):
            lines._sync_package_values()
        return lines

    def write(self, vals):
        result = super().write(vals)
        if 'package_id' in vals and not self.env.context.get('skip_package_values_sync'):
            self._sync_package_values()
        return result

    def _is_applied_reception_line(self):
        """Línea de recepción cuyo paquete ya se creó con el botón Aplicar."""
        self.ensure_one()
        return (self.picking_type_code == 'incoming'
                and bool(self.result_package_id)
                and self.state not in ('done', 'cancel'))

    @api.ondelete(at_uninstall=False)
    def _unlink_except_applied_reception(self):
        # La cancelación del traslado sí debe poder limpiar las líneas
        if self.env.context.get('flt_allow_unlink_applied'):
            return
        if any(line._is_applied_reception_line() for line in self):
            raise UserError(
                "No se puede eliminar una línea de recepción cuyo paquete ya fue aplicado."
            )

    @api.onchange('package_id')
    def _onchange_package_id(self):
        for line in self:
            if line.package_id and line.picking_type_code != 'incoming':
                for field_name, value in line._get_package_values().items():
                    line[field_name] = value

    @api.onchange('quant_id')
    def _onchange_quant_id_sync_package(self):
        for line in self:
            quant = line.quant_id
            if (not quant or not quant.package_id
                    or line.picking_type_code == 'incoming'):
                continue

            line.package_id = quant.package_id
            for field_name, value in line._get_package_values().items():
                line[field_name] = value

    def _get_package_values(self):
        self.ensure_one()
        package = self.package_id
        quants = package.quant_ids
        cantidad_conos = sum(quants.mapped('cantidad_conos'))
        tara_cono_total = sum(quant.cantidad_conos * quant.tara_cono for quant in quants)
        tara_cono = tara_cono_total / cantidad_conos if cantidad_conos else 0.0

        cone_tares = {quant.tara_cono for quant in quants if quant.cantidad_conos}
        cono = False
        if len(cone_tares) == 1:
            cono = self.env['tipo.cono'].search([('tara_cono', '=', tara_cono)], limit=1)

        return {
            'cantidad_conos': cantidad_conos,
            'cono_id': cono.id if cono else False,
            'package_type_id': package.package_type_id.id or False,
            'tara_bolsa': package.package_type_id.base_weight or 0.0,
            'tara_cono': tara_cono,
            'tara_cono_total': (package.package_type_id.base_weight or 0.0) + tara_cono_total,
            'peso_bruto': package.peso_bruto,
            'peso_neto': package.peso_neto,
            'quantity': package.peso_neto,
        }

    def _sync_package_values(self):
        for line in self:
            if line.package_id and line.picking_type_code != 'incoming':
                super(StockMoveLine, line).write(line._get_package_values())

    @api.depends('package_type_id')
    def _compute_tara_bolsa(self):
        for record in self:
            if not record.exists() or record.state == 'done':
                continue 
            record.tara_bolsa = record.package_type_id.base_weight or 0.0

    @api.depends('cono_id')
    def _compute_tara_cono(self):
        for record in self:
            if not record.exists() or record.state == 'done':
                continue
            record.tara_cono = record.cono_id.tara_cono or 0.0

    @api.depends('tara_bolsa', 'tara_cono', 'cantidad_conos')
    def _compute_tara_cono_total(self):
        for record in self:
            record.tara_cono_total = (record.tara_bolsa or 0.0) + (record.tara_cono or 0.0) * (record.cantidad_conos or 0)
            
    

    def _neto_es_cantidad(self):
        """El neto en kg solo es la cantidad cuando la línea se mide en peso.

        En productos por unidades (avíos) la cantidad son unidades y el kg
        bruto/neto es solo el pesaje, así que no debe pisar la cantidad.
        """
        self.ensure_one()
        categ_peso = self.env.ref('uom.product_uom_categ_kgm', raise_if_not_found=False)
        uom = self.product_uom_id or self.product_id.uom_id
        return not uom or not categ_peso or uom.category_id == categ_peso

    @api.depends('peso_bruto', 'tara_cono_total')
    def _compute_peso_neto(self):
        for record in self:
            if not record.exists() or record.state == 'done':
                continue
            try:
                value = (record.peso_bruto or 0.0) - (record.tara_cono_total or 0.0)
                record.peso_neto = value
                if value != 0 and record._neto_es_cantidad():
                    record.quantity = value
            except Exception:
                continue

    def _inverse_peso_neto(self):
        for record in self:
            if record._neto_es_cantidad():
                record.quantity = record.peso_neto

    @api.onchange('peso_neto')
    def _onchange_peso_neto(self):
        for record in self:
            if record._neto_es_cantidad():
                record.quantity = record.peso_neto

    def _reopen_move_details(self):
        """Reopen the detailed operations dialog so it never closes after a button."""
        move = self.mapped('move_id')[:1]
        if move:
            return move.action_show_details()
        return False

    def action_duplicar(self):
        for record in self:
            record.copy({
                'result_package_id': False,
                'peso_bruto': 0.0,
                'peso_neto': 0.0,
                'quantity': 0.0,
            })
        return self._reopen_move_details()

    def action_apply_package(self):
        self.ensure_one()
        if self.picking_id.picking_type_code != 'incoming':
            raise UserError("Solo se pueden crear paquetes desde recepciones.")
        if self.picking_id.state in ('done', 'cancel'):
            raise UserError("No se pueden crear paquetes en un traslado cerrado.")
        if self.result_package_id:
            raise UserError("Esta línea ya tiene un paquete asignado.")
        if not self.package_type_id:
            raise UserError("Debe seleccionar un tipo de bolsa antes de crear el paquete.")

        package = self.env['stock.quant.package'].create({
            'package_type_id': self.package_type_id.id,
        })
        package.name = package._get_next_name_for_product(self.product_id)
        self.result_package_id = package

        quantity = self.quantity
        if quantity <= 0:
            raise UserError("La cantidad de la línea debe ser mayor que cero para aplicar el paquete.")

        inventory_location = self.product_id.with_company(
            self.company_id
        ).property_stock_inventory
        if not inventory_location:
            raise UserError("El producto no tiene configurada una ubicación de ajuste de inventario.")

        move = self.env['stock.move'].with_context(
            default_picking_id=False,
        ).create({
            'name': self._PACKAGE_APPLICATION_MOVE_NAME,
            'picking_id': False,
            'origin': self.picking_id.name,
            'product_id': self.product_id.id,
            'product_uom': self.product_uom_id.id,
            'product_uom_qty': quantity,
            'company_id': self.company_id.id,
            'location_id': inventory_location.id,
            'location_dest_id': self.location_dest_id.id,
            'restrict_partner_id': self.owner_id.id,
            'is_inventory': True,
            'picked': True,
            'state': 'confirmed',
            'move_line_ids': [(0, 0, {
                'product_id': self.product_id.id,
                'product_uom_id': self.product_uom_id.id,
                'quantity': quantity,
                'company_id': self.company_id.id,
                'location_id': inventory_location.id,
                'location_dest_id': self.location_dest_id.id,
                'lot_id': self.lot_id.id,
                'lot_name': self.lot_name,
                'package_id': False,
                'result_package_id': package.id,
                'owner_id': self.owner_id.id,
                'picked': True,
                'cantidad_conos': self.cantidad_conos,
                'cono_id': self.cono_id.id,
                'package_type_id': self.package_type_id.id,
                'tara_bolsa': self.tara_bolsa,
                'tara_cono': self.tara_cono,
                'peso_bruto': self.peso_bruto,
                'peso_neto': self.peso_neto,
            })],
        })
        move._action_done()
        
        return self._reopen_move_details()

    def action_print_zpl_label(self):
        self.ensure_one()
        if self.picking_id.picking_type_code != 'incoming' or self.picking_id.state == 'cancel':
            raise UserError("La etiqueta ZPL desde la línea solo está disponible para recepciones activas.")
        if not self.result_package_id:
            raise UserError("Debe crear el paquete antes de imprimir la etiqueta.")

        if self.picking_id.state == 'done':
            report = self.env['ir.actions.report'].search([
                ('report_name', '=', 'stock.label_package_template_view')
            ], limit=1)
            if not report:
                raise UserError("No se encontró la acción de informe para la etiqueta del paquete.")
            return report.report_action(self.result_package_id)

        report = self.env.ref('flt_stock_extended.action_report_move_line_package_zpl', raise_if_not_found=False)
        if not report:
            raise UserError("No se encontró el informe ZPL para la línea de movimiento.")
        return report.report_action(self)

    def _action_done(self):
        """Override to pass custom fields in context for stock.quant updates"""
        for ml in self:
            ctx = dict(ml.env.context or {})
            ctx.update({
                'quant_cantidad_conos': ml.cantidad_conos or 0,
                'quant_tara_cono': ml.tara_cono or 0.0,
                'quant_peso_bruto': ml.peso_bruto or 0.0,
                'move_line_location_id': ml.location_id.id,
                'move_line_location_dest_id': ml.location_dest_id.id,
                'move_line_package_id': ml.package_id.id if ml.package_id else False,
                'move_line_result_package_id': ml.result_package_id.id if ml.result_package_id else False,
            })
            super(StockMoveLine, ml.with_context(ctx))._action_done()
        return True