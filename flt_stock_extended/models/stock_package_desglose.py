# -*- coding: utf-8 -*-
from markupsafe import Markup
from odoo import models, fields, api
from odoo.exceptions import UserError
from .stock_package_dispatch_wizard import ESTADOS_TOLERANCIA

class StockPackagesDesglose(models.Model):
    _name = 'stock.packages.desglose'
    _description = 'Desglose y reempacado de bolsas'
    _inherit = ['mail.thread', 'mail.activity.mixin']

    state = fields.Selection([
        ('draft', 'Abierto'),
        ('done', 'Cerrado')
    ], string="Estado", default='draft', required=True, copy=False, tracking=True)

    source_line_ids = fields.One2many('stock.packages.desglose.source', 'desglose_id', string="Paquetes de Origen")
    dest_line_ids = fields.One2many('stock.packages.desglose.dest', 'desglose_id', string="Nuevos Paquetes (Destino)")

    theoretical_conos = fields.Integer(compute='_compute_theoreticals', string="Conos")
    theoretical_bruto = fields.Float(compute='_compute_theoreticals', string="Kg bruto", digits='Stock Weight')
    theoretical_neto = fields.Float(compute='_compute_theoreticals', string="Neto", digits='Stock Weight')

    packed_conos = fields.Integer(compute='_compute_packed', string="Conos")
    packed_bruto = fields.Float(compute='_compute_packed', string="Kg bruto", digits='Stock Weight')
    packed_neto = fields.Float(compute='_compute_packed', string="Neto", digits='Stock Weight')

    remaining_conos = fields.Integer(compute='_compute_remainings', string="Conos")
    remaining_bruto = fields.Float(compute='_compute_remainings', string="Kg bruto", digits='Stock Weight')
    remaining_neto = fields.Float(compute='_compute_remainings', string="Neto", digits='Stock Weight')

    # Datos del despacho cuando el desglose se abre desde la selección masiva de paquetes.
    # Un modelo regular no puede tener Many2one a un modelo transitorio: se guarda el id.
    dispatch_wizard_ref = fields.Integer(string="Asistente de despacho", copy=False)
    origin_move_id = fields.Many2one('stock.move', string="Movimiento de despacho", readonly=True, copy=False)
    origin_picking_id = fields.Many2one(related='origin_move_id.picking_id', string="Despacho", store=True)
    dispatch_demand_qty = fields.Float(string="Demanda", digits='Stock Weight', readonly=True, copy=False)
    dispatch_base_qty = fields.Float(string="Neto ya seleccionado", digits='Stock Weight', readonly=True, copy=False,
                                     help="Neto de los paquetes seleccionados para el despacho sin contar los que se desglosan.")
    dispatch_target_qty = fields.Float(compute='_compute_dispatch_values', string="Falta cubrir", digits='Stock Weight')
    dispatch_selected_new_qty = fields.Float(compute='_compute_dispatch_values', string="Neto nuevo a despachar",
                                             digits='Stock Weight')
    dispatch_difference_qty = fields.Float(compute='_compute_dispatch_values', string="Diferencia resultante",
                                           digits='Stock Weight')
    # Tolerancia de venta del despacho: misma regla que se aplica al validar
    dispatch_tolerancia_qty = fields.Float(related='origin_move_id.tolerancia_venta', string="Tolerancia")
    dispatch_max_tolerancia_qty = fields.Float(compute='_compute_dispatch_values', string="Máximo con tolerancia",
                                               digits='Stock Weight')
    dispatch_estado_tolerancia = fields.Selection(ESTADOS_TOLERANCIA, compute='_compute_dispatch_values',
                                                  string="Estado")
    source_packages_display = fields.Char(compute='_compute_source_packages_display', string="Paquetes de origen")

    @api.depends('source_line_ids.package_id')
    def _compute_source_packages_display(self):
        for rec in self:
            rec.source_packages_display = ", ".join(rec.source_line_ids.package_id.mapped('name'))

    @api.depends('dispatch_demand_qty', 'dispatch_base_qty', 'dispatch_tolerancia_qty',
                 'dest_line_ids.select_for_dispatch', 'dest_line_ids.peso_neto', 'dest_line_ids.package_archived')
    def _compute_dispatch_values(self):
        for rec in self:
            selected_new = sum(rec._get_active_dest_lines().filtered('select_for_dispatch').mapped('peso_neto'))
            rec.dispatch_target_qty = rec.dispatch_demand_qty - rec.dispatch_base_qty
            rec.dispatch_selected_new_qty = selected_new
            rec.dispatch_difference_qty = rec.dispatch_base_qty + selected_new - rec.dispatch_demand_qty
            rec.dispatch_max_tolerancia_qty = rec.dispatch_demand_qty + (rec.dispatch_tolerancia_qty or 0.0)
            rec.dispatch_estado_tolerancia = (
                rec.origin_move_id._get_estado_tolerancia_venta(rec.dispatch_base_qty + selected_new)
                if rec.origin_move_id else False
            )

    @api.depends('source_line_ids.cantidad_conos', 'source_line_ids.peso_bruto', 'source_line_ids.peso_neto')
    def _compute_theoreticals(self):
        for rec in self:
            rec.theoretical_conos = sum(rec.source_line_ids.mapped('cantidad_conos'))
            rec.theoretical_bruto = sum(rec.source_line_ids.mapped('peso_bruto'))
            rec.theoretical_neto = sum(rec.source_line_ids.mapped('peso_neto'))

    def _get_active_dest_lines(self):
        """Líneas de destino que cuentan: las de paquetes archivados quedan solo como registro."""
        self.ensure_one()
        return self.dest_line_ids.filtered(lambda l: not l.package_archived)

    @api.depends('dest_line_ids.cantidad_conos', 'dest_line_ids.peso_bruto', 'dest_line_ids.peso_neto',
                 'dest_line_ids.package_archived')
    def _compute_packed(self):
        for rec in self:
            lines = rec._get_active_dest_lines()
            rec.packed_conos = sum(lines.mapped('cantidad_conos'))
            rec.packed_bruto = sum(lines.mapped('peso_bruto'))
            rec.packed_neto = sum(lines.mapped('peso_neto'))

    @api.depends('theoretical_conos', 'theoretical_bruto', 'theoretical_neto',
                 'packed_conos', 'packed_bruto', 'packed_neto')
    def _compute_remainings(self):
        for rec in self:
            rec.remaining_conos = rec.packed_conos - rec.theoretical_conos
            rec.remaining_bruto = rec.packed_bruto - rec.theoretical_bruto
            rec.remaining_neto = rec.packed_neto - rec.theoretical_neto

    def action_finalizar(self):
        self.ensure_one()

        if self.state == 'done':
            raise UserError("Este registro ya se encuentra cerrado.")

        if not self.source_line_ids:
            raise UserError("Debe agregar al menos un paquete de origen.")
        
        if not self._get_active_dest_lines():
            raise UserError("Debe generar al menos un paquete nuevo de destino.")

        if self.remaining_conos != 0:
            raise UserError("No puede finalizar. La cantidad de conos restantes debe ser exactamente cero.")

        # Los paquetes de origen se vacían: se liberan antes sus reservas en el despacho de origen,
        # tanto si se finaliza desde el despacho como desde el menú de Inventario
        move = self.origin_move_id
        if move and move.state not in ('done', 'cancel'):
            source_packages = self.source_line_ids.mapped('package_id')
            move.move_line_ids.filtered(lambda ml: ml.package_id in source_packages).unlink()

        unapplied_lines = self.dest_line_ids.filtered(lambda l: not l.is_applied)
        for line in unapplied_lines:
            line.action_apply_line()

        Quant = self.env['stock.quant'].with_context(inventory_mode=True)
        quants_to_apply = self.env['stock.quant']

        for source_line in self.source_line_ids:
            for quant in source_line.package_id.quant_ids:
                quant.cantidad_conos = 0
                quant.tara_cono = 0.0
                quant.inventory_quantity = 0.0
                quants_to_apply |= quant

        if quants_to_apply:
            quants_to_apply.action_apply_inventory()

        self.write({'state': 'done'})
        self.message_post(
            body=Markup(f"<p>Se finalizó el desglose y reempacado. El registro quedó en estado <b>Cerrado</b> con <b>{self.remaining_conos}</b> conos restantes.</p>"),
        )

    # -------------------------------------------------------------------------
    # Flujo desde la selección masiva de paquetes del despacho
    # -------------------------------------------------------------------------
    def _get_dispatch_form_action(self):
        self.ensure_one()
        return {
            'name': "Desglose de paquetes para despacho",
            'type': 'ir.actions.act_window',
            'res_model': self._name,
            'res_id': self.id,
            'view_mode': 'form',
            'views': [(self.env.ref('flt_stock_extended.view_stock_packages_desglose_dispatch_form').id, 'form')],
            'target': 'new',
            # flt_desglose_dispatch indica a los botones de línea que deben reabrir este diálogo
            'context': {'dialog_size': 'extra-large', 'flt_desglose_dispatch': True},
        }

    def _open_from_dispatch_wizard(self, wizard):
        """Abre el desglose como paso del asistente de despacho dado.

        El asistente puede ser otro distinto al que creó el desglose (se cerró y se volvió a abrir
        la selección), así que se vuelve a enlazar y se recalculan los datos del despacho.
        """
        self.ensure_one()
        vals = {'dispatch_wizard_ref': wizard.id}
        if self.state == 'draft':
            sources = self.source_line_ids.mapped('package_id')
            base_lines = wizard.line_ids.filtered(
                lambda l: l.selected and not l.to_breakdown and l.package_id not in sources
            )
            vals.update({
                'dispatch_demand_qty': wizard.demand_qty,
                'dispatch_base_qty': sum(base_lines.mapped('peso_neto')),
            })
        self.write(vals)
        return self._get_dispatch_form_action()

    def action_open_from_dispatch(self):
        """Botón de la lista de desgloses en la selección de paquetes."""
        self.ensure_one()
        wizard = self.env['stock.package.dispatch.wizard'].browse(
            self.env.context.get('flt_dispatch_wizard_id')
        ).exists()
        if not wizard:
            raise UserError(
                "La selección de paquetes del despacho ya no está disponible. "
                "Vuelva a abrir la selección desde el despacho."
            )
        return self._open_from_dispatch_wizard(wizard)

    def _get_dispatch_wizard(self):
        self.ensure_one()
        wizard = self.env['stock.package.dispatch.wizard'].browse(self.dispatch_wizard_ref).exists()
        if not wizard:
            raise UserError(
                "La selección de paquetes del despacho ya no está disponible. "
                "Vuelva a abrir la selección desde el despacho."
            )
        return wizard

    def action_finalizar_and_return(self):
        """Finaliza el desglose y vuelve a la selección masiva con los nuevos paquetes."""
        self.ensure_one()
        wizard = self._get_dispatch_wizard()
        source_packages = self.source_line_ids.mapped('package_id')

        self.action_finalizar()

        new_packages_vals = [
            (line.package_id, line.select_for_dispatch)
            for line in self._get_active_dest_lines()
            if line.package_id
        ]
        wizard._apply_breakdown_result(source_packages, new_packages_vals)
        return wizard._get_reopen_action()

    def action_return_to_selection(self):
        """Vuelve a la selección masiva sin finalizar: el desglose queda en curso."""
        self.ensure_one()
        return self._get_dispatch_wizard()._get_reopen_action()

    def action_cancel_and_return(self):
        """Descarta el desglose sin aplicar y vuelve a la selección masiva."""
        self.ensure_one()
        wizard = self._get_dispatch_wizard()
        if self.dest_line_ids.filtered('is_applied'):
            raise UserError(
                "Ya hay paquetes nuevos aplicados en este desglose. Debe finalizarlo para que el inventario quede correcto."
            )
        self.unlink()
        return wizard._get_reopen_action()


class StockPackagesDesgloseSource(models.Model):
    _name = 'stock.packages.desglose.source'
    _description = 'Paquete de Origen para Desglose'

    desglose_id = fields.Many2one('stock.packages.desglose', ondelete='cascade')
    package_id = fields.Many2one('stock.quant.package', string="Paquete", required=True)
    # Según la lógica de la empresa un paquete contiene un único producto
    product_id = fields.Many2one('product.product', string="Producto", compute='_compute_package_data', store=True)
    descripcion = fields.Text(related='product_id.product_tmpl_id.descripcion', string="Descripción")
    color_code = fields.Char(related='product_id.product_tmpl_id.product_color_id.codigo', string="Código color")
    cantidad_conos = fields.Integer(string="Conos", compute='_compute_package_data', store=True)
    peso_neto = fields.Float(string="Neto", compute='_compute_package_data', store=True, digits='Stock Weight')
    peso_bruto = fields.Float(string="Kg bruto", compute='_compute_package_data', store=True, digits='Stock Weight')

    @api.depends('package_id')
    def _compute_package_data(self):
        for line in self:
            if line.package_id:
                quants = line.package_id.quant_ids
                conos = sum(quants.mapped('cantidad_conos'))
                neto = sum(quants.mapped('quantity'))

                line.product_id = quants[:1].product_id
                line.cantidad_conos = conos
                line.peso_neto = neto
                # Se toma el kg bruto del paquete, que respeta lo pesado en la balanza
                line.peso_bruto = line.package_id.peso_bruto
            else:
                line.product_id = False
                line.cantidad_conos = 0
                line.peso_neto = 0.0
                line.peso_bruto = 0.0


class StockPackagesDesgloseDest(models.Model):
    _name = 'stock.packages.desglose.dest'
    _description = 'Nuevo Paquete Destino'

    desglose_id = fields.Many2one('stock.packages.desglose', ondelete='cascade')
    location_id = fields.Many2one(
        'stock.location', 
        string="Ubicación Destino", 
        required=True,
        domain=[('usage', '=', 'internal')]
    )
    package_type_id = fields.Many2one('stock.package.type', string="Tipo de bolsa", required=True)
    cono_id = fields.Many2one('tipo.cono', string="Tipo de cono")
    cantidad_conos = fields.Integer(string="Conos")
    peso_bruto = fields.Float(string="Kg bruto", digits='Stock Weight')
    tara_bolsa = fields.Float(compute='_compute_tara_bolsa', readonly=False, store=True, digits='Stock Weight')
    tara_cono = fields.Float(compute='_compute_tara_cono', readonly=False, store=True, digits='Stock Weight')
    tara_cono_total = fields.Float(string="Tara total", compute='_compute_tara_cono_total', store=True, digits='Stock Weight')
    peso_neto = fields.Float(string="Neto", compute='_compute_peso_neto', store=True, digits='Stock Weight', readonly=False)
    
    package_id = fields.Many2one('stock.quant.package', string="Paquete Creado", readonly=True, copy=False)
    is_applied = fields.Boolean(string="Aplicado", default=False, copy=False)
    package_archived = fields.Boolean(string="Archivado", compute='_compute_package_archived')
    select_for_dispatch = fields.Boolean(string="Llevar al despacho", copy=False,
                                         help="El paquete nuevo vuelve marcado a la selección del despacho.")

    def write(self, vals):
        # Una línea aplicada ya generó su paquete: solo se permite marcarla para el despacho
        allowed = {'select_for_dispatch', 'package_id', 'is_applied'}
        if set(vals) - allowed and self.filtered('is_applied'):
            raise UserError("No se puede modificar una línea que ya fue aplicada.")
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_applied(self):
        if self.filtered('is_applied'):
            raise UserError("No se puede eliminar una línea que ya fue aplicada.")

    @api.depends('package_id.active')
    def _compute_package_archived(self):
        for line in self:
            line.package_archived = bool(line.package_id) and not line.package_id.active

    def action_archive_package(self):
        """Archiva el paquete creado por la línea.

        Con el desglose abierto los paquetes de origen aún tienen el stock: el paquete nuevo se
        anula y la línea deja de contar para que se vuelva a empacar. Con el desglose cerrado es
        un archivado normal, que se puede revertir.
        """
        for line in self:
            if not line.is_applied or not line.package_id:
                raise UserError("La línea aún no ha creado un paquete.")
            if line.package_archived:
                raise UserError("El paquete %s ya está archivado." % line.package_id.name)
            is_open = line.desglose_id.state == 'draft'
            package = line.package_id
            package.with_context(flt_archive_from_line=True)._archive_packages(save_content=not is_open)
            line.desglose_id.message_post(
                body=Markup("<p>Se archivó el paquete <b>%s</b>%s.</p>") % (
                    package.name,
                    " y su contenido quedó disponible para volver a empacar" if is_open else ""),
            )
        return self._get_dispatch_reopen_action()

    @api.onchange('desglose_id')
    def _onchange_desglose_id(self):
        if self.desglose_id and self.desglose_id.source_line_ids and not self.location_id:
            self.location_id = self.desglose_id.source_line_ids[0].package_id.location_id

    @api.depends('package_type_id')
    def _compute_tara_bolsa(self):
        for line in self:
            line.tara_bolsa = line.package_type_id.base_weight or 0.0

    @api.depends('cono_id')
    def _compute_tara_cono(self):
        for line in self:
            line.tara_cono = line.cono_id.tara_cono or 0.0

    @api.depends('tara_bolsa', 'tara_cono', 'cantidad_conos')
    def _compute_tara_cono_total(self):
        for line in self:
            line.tara_cono_total = (line.tara_bolsa or 0.0) + (line.tara_cono or 0.0) * (line.cantidad_conos or 0)

    @api.depends('peso_bruto', 'tara_cono_total')
    def _compute_peso_neto(self):
        for line in self:
            line.peso_neto = (line.peso_bruto or 0.0) - (line.tara_cono_total or 0.0)

    def action_apply_line(self):
        for line in self:
            if line.is_applied:
                raise UserError("Esta línea ya ha sido aplicada.")
            
            if line.desglose_id.state == 'done':
                raise UserError("No se pueden aplicar líneas en un registro cerrado.")

            products = line.desglose_id.source_line_ids.mapped('package_id.quant_ids.product_id')
            if not products:
                raise UserError("Los paquetes seleccionados no tienen inventario/productos.")
            if len(products) > 1:
                raise UserError("Los paquetes de origen contienen múltiples productos. Solo se permite reempacar un producto a la vez.")

            product = products[0]
            Quant = self.env['stock.quant'].with_context(inventory_mode=True)

            new_package = self.env['stock.quant.package'].create({
                'package_type_id': line.package_type_id.id,
            })

            new_quant = Quant.create({
                'product_id': product.id,
                'location_id': line.location_id.id,
                'package_id': new_package.id,
            })

            new_quant.write({
                'cantidad_conos': line.cantidad_conos or 0,
                'tara_cono': line.tara_cono or 0.0,
                'peso_bruto_registrado': line.peso_bruto or 0.0,
                'inventory_quantity': line.peso_neto,
            })

            new_quant.action_apply_inventory()
            
            line.write({
                'package_id': new_package.id,
                'is_applied': True,
            })
            line.desglose_id.message_post(
                body=Markup(f"<p>Se aplicó la línea de destino: <b>{new_package.name}</b> en <b>{line.location_id.display_name}</b></p>."),
            )

        # En un diálogo, un botón que no devuelve acción cierra la ventana: se reabre el desglose
        return self._get_dispatch_reopen_action()

    def _get_dispatch_reopen_action(self):
        if self.env.context.get('flt_desglose_dispatch') and len(self.desglose_id) == 1:
            return self.desglose_id._get_dispatch_form_action()
        return False

    def action_copy_line(self):
        self.ensure_one()
        new_line = self.copy(default={
            'peso_bruto': 0.0,
            'package_id': False,
            'is_applied': False,
            'tara_bolsa': self.tara_bolsa,
            'tara_cono': self.tara_cono,
        })
        return self._get_dispatch_reopen_action() or new_line

    def action_print_label(self):
        self.ensure_one()
        if not self.package_id:
            raise UserError("Debe aplicar la línea antes de imprimir la etiqueta del paquete.")

        # Search for the report action using the template name
        report = self.env['ir.actions.report'].search([
            ('report_name', '=', 'stock.label_package_template_view')
        ], limit=1)

        if not report:
            raise UserError("No se encontró la acción de informe para la etiqueta del paquete.")

        action = report.report_action(self.package_id)
        # La impresión no debe cerrar el diálogo del desglose abierto desde el despacho
        action['close_on_report_download'] = False
        return action