# -*- coding: utf-8 -*-
from odoo import api, models, fields
from odoo.exceptions import UserError

class StockQuant(models.Model):
    _inherit = 'stock.quant'
    
    cantidad_conos = fields.Integer(string="Conos")
    tara_cono = fields.Float(string="Tara cono unitaria", digits='Stock Weight')
    # Kg bruto tal como se pesó en la balanza: el paquete lo muestra sin recalcularlo
    peso_bruto_registrado = fields.Float(string="Kg bruto registrado", digits='Stock Weight')
    descripcion = fields.Text(
        string="Descripción",
        related='product_id.product_tmpl_id.descripcion',
        readonly=True,
    )
    # Propiedades de la codificación: se almacenan (store=True) porque
    # Odoo solo permite agrupar por campos guardados en base de datos.
    product_familia_id = fields.Many2one(
        related='product_id.product_tmpl_id.product_familia_id',
        string="Familia",
        readonly=True,
        store=True,
    )
    product_rubro_id = fields.Many2one(
        related='product_id.product_tmpl_id.product_rubro_id',
        string="Rubro",
        readonly=True,
        store=True,
    )
    product_material_id = fields.Many2one(
        related='product_id.product_tmpl_id.product_material_id',
        string="Material",
        readonly=True,
        store=True,
    )
    product_detalle_id = fields.Many2one(
        related='product_id.product_tmpl_id.product_detalle_id',
        string="Detalle",
        readonly=True,
        store=True,
    )
    product_titulo_id = fields.Many2one(
        related='product_id.product_tmpl_id.product_titulo_id',
        string="Título",
        readonly=True,
        store=True,
    )
    product_type_id = fields.Many2one(
        related='product_id.product_tmpl_id.product_type_id',
        string="Tipo",
        readonly=True,
        store=True,
    )
    product_model_id = fields.Many2one(
        related='product_id.product_tmpl_id.product_model_id',
        string="Modelo",
        readonly=True,
        store=True,
    )
    product_tenido_id = fields.Many2one(
        related='product_id.product_tmpl_id.product_tenido_id',
        string="Teñido",
        readonly=True,
        store=True,
    )
    product_color_id = fields.Many2one(
        related='product_id.product_tmpl_id.product_color_id',
        string="Color",
        readonly=True,
        store=True,
    )
    product_medida_id = fields.Many2one(
        related='product_id.product_tmpl_id.product_medida_id',
        string="Medida",
        readonly=True,
        store=True,
    )
    product_texto_id = fields.Many2one(
        related='product_id.product_tmpl_id.product_texto_id',
        string="Texto",
        readonly=True,
        store=True,
    )
    product_talla_id = fields.Many2one(
        related='product_id.product_tmpl_id.product_talla_id',
        string="Talla",
        readonly=True,
        store=True,
    )
    product_otros_id = fields.Many2one(
        related='product_id.product_tmpl_id.product_otros_id',
        string="Otros Atributos",
        readonly=True,
        store=True,
    )
    procuct_color_family_id = fields.Many2one(
        related='product_id.product_tmpl_id.color_family_id',
        string="Familia de color",
        readonly=True,
    )
    product_color_name = fields.Char(
        related='product_id.product_tmpl_id.product_color_id.name',
        string="Nombre color",
        readonly=True,
    )
    paquetes = fields.Integer(
        string="# Paquetes",
        compute='_compute_paquetes',
        store=True, 
    ) 
    peso_bruto = fields.Float(
        string="Kg bruto",
        related='package_id.peso_bruto',
        readonly=True,
        digits='Stock Weight',
    )
    agrupacion_total = fields.Char(
        string="Total",
        compute='_compute_agrupacion_total',
        store=True,
        default="Total"
    )

    def _compute_agrupacion_total(self):
        for quant in self:
            quant.agrupacion_total = "Total"

    @api.depends('package_id')
    def _compute_paquetes(self):
        for quant in self:
            quant.paquetes = 1 if quant.package_id else 0

    def action_print_label(self):
        self.ensure_one()
        if not self.package_id:
            raise UserError("Debe asignar un paquete antes de imprimir la etiqueta.")

        report = self.env['ir.actions.report'].search([
            ('report_name', '=', 'stock.label_package_template_view')
        ], limit=1)
        if not report:
            raise UserError("No se encontró la acción de informe para la etiqueta del paquete.")

        return report.report_action(self.package_id)

    def action_archive_package(self):
        """Archiva los paquetes de los quants seleccionados; los quants sin paquete se ignoran."""
        packages = self.package_id.filtered('active')
        if packages:
            packages.action_archive()
        return True

    def _update_available_quantity(self, product_id, location_id, quantity=0, lot_id=None, package_id=None, owner_id=None, in_date=None, **kwargs):
        """Override to retrieve custom fields from context and update quant accordingly"""
        
        cantidad_conos = self.env.context.get('quant_cantidad_conos', 0)
        tara_cono = self.env.context.get('quant_tara_cono', 0.0)
        
        move_line_location_id = self.env.context.get('move_line_location_id')
        move_line_package_id = self.env.context.get('move_line_package_id')
        
        package_id_val = package_id.id if package_id else False
        is_source = (location_id.id == move_line_location_id and package_id_val == move_line_package_id)
        
        if is_source:
            cantidad_conos = -cantidad_conos
        
        res = super(StockQuant, self)._update_available_quantity(product_id, location_id, quantity, lot_id=lot_id, package_id=package_id, owner_id=owner_id, in_date=in_date, **kwargs)
        
        if quantity and ('quant_cantidad_conos' in self.env.context or 'quant_tara_cono' in self.env.context):
            self = self.sudo()
            quants = self._gather(product_id, location_id, lot_id=lot_id, package_id=package_id, owner_id=owner_id, strict=True)
            if quants:
                quant = quants[0]
                vals = {
                    'cantidad_conos': quant.cantidad_conos + cantidad_conos,
                    'tara_cono': tara_cono or quant.tara_cono,
                }
                if 'quant_peso_bruto' in self.env.context:
                    vals['peso_bruto_registrado'] = quant._get_peso_bruto_registrado_actualizado(
                        quantity, self.env.context.get('quant_peso_bruto') or 0.0, is_source)
                quant.write(vals)

        return res

    def _get_peso_bruto_registrado_actualizado(self, quantity, peso_bruto, is_source):
        """Kg bruto pesado que queda en el quant después de un movimiento.

        Al entrar se suma el kg bruto registrado en la línea. Al salir se descuenta
        en proporción al neto que sale, para que una salida parcial no deje el
        paquete en cero ni en negativo.
        """
        self.ensure_one()
        if not is_source:
            return self.peso_bruto_registrado + peso_bruto
        # El quant ya fue actualizado: la cantidad anterior es la actual menos el movimiento
        cantidad_anterior = self.quantity - quantity
        if self.quantity <= 0 or cantidad_anterior <= 0:
            return 0.0
        return self.peso_bruto_registrado * self.quantity / cantidad_anterior

    def _get_inventory_fields_create(self):
        inventory_fields_create = super()._get_inventory_fields_create()
        inventory_fields_create += ['cantidad_conos', 'tara_cono', 'peso_bruto_registrado']
        return inventory_fields_create
