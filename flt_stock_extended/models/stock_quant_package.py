# -*- coding: utf-8 -*-
from odoo import api, models, fields

class StockQuantPackage(models.Model):
    _inherit = 'stock.quant.package'

    cantidad_conos = fields.Integer(string="Conos", compute='_compute_totals', store=True)
    peso_bruto = fields.Float(string="Kg bruto", compute='_compute_totals', store=True, digits='Stock Weight')
    peso_neto = fields.Float(string="Neto", compute='_compute_totals', store=True, digits='Stock Weight')
    
    name = fields.Char(
        string='Package Reference', 
        compute='_compute_dynamic_name', 
        store=True, 
        copy=False
    )

    def _get_next_name_for_product(self, product):
        prefix = str(product.product_tmpl_id.product_template_id)
        seq_code = f"stock.quant.package.custom.{prefix}"
        sequence_obj = self.env['ir.sequence'].sudo()
        sequence = sequence_obj.search([('code', '=', seq_code)], limit=1)

        if not sequence:
            sequence = sequence_obj.create({
                'name': f"Package Sequence for {prefix}",
                'code': seq_code,
                'implementation': 'standard',
                'padding': 8,
                'number_increment': 1,
                'number_next': 1,
                'use_date_range': False
            })

        return f"{prefix}-{sequence.next_by_id()}"

    @api.depends('quant_ids.product_id.product_tmpl_id.product_template_id')
    def _compute_dynamic_name(self):
        for package in self:
            if not package.quant_ids or not package.quant_ids[0].product_id.product_tmpl_id:
                if not package.name:
                    package.name = f"PACK-{str(package.id).zfill(8)}"
                continue
                
            prefix = str(package.quant_ids[0].product_id.product_tmpl_id.product_template_id)
            
            if package.name and package.name.startswith(f"{prefix}-"):
                continue

            package.name = package._get_next_name_for_product(package.quant_ids[0].product_id)

    @api.depends('quant_ids.quantity', 'quant_ids.cantidad_conos', 'quant_ids.tara_cono',
                 'quant_ids.peso_bruto_registrado', 'package_type_id.base_weight')
    def _compute_totals(self):
        for package in self:
            quants = package.quant_ids
            conos = sum(quants.mapped('cantidad_conos'))
            # Net weight is directly the sum of stock quantity in the package
            neto = sum(quants.mapped('quantity'))

            # Se respeta el kg bruto pesado en la balanza. Solo los paquetes
            # antiguos, que no lo tienen registrado, lo calculan con las taras.
            registrados = quants.filtered('peso_bruto_registrado')
            if registrados:
                bruto = sum(registrados.mapped('peso_bruto_registrado'))
                sin_registro = quants - registrados
                bruto += sum(sin_registro.mapped('quantity'))
                bruto += sum(q.cantidad_conos * q.tara_cono for q in sin_registro)
            else:
                total_tara_cono = sum(q.cantidad_conos * q.tara_cono for q in quants)
                # Bag/Package tare applied once per package
                tara_bolsa = package.package_type_id.base_weight or 0.0
                bruto = neto + total_tara_cono + tara_bolsa

            package.cantidad_conos = conos
            package.peso_neto = neto
            package.peso_bruto = bruto

    def _get_kg_neto_unidades(self):
        """Kg neto de un paquete de producto en unidades (avíos), para la etiqueta.

        La cantidad del quant son unidades, así que el neto en kg sale del kg bruto
        pesado en la balanza menos la tara de conos y de la bolsa. Los paquetes sin
        kg bruto registrado usan el peso unitario del producto.
        """
        self.ensure_one()
        quants = self.quant_ids
        registrados = quants.filtered('peso_bruto_registrado')
        if not registrados:
            return sum(q.quantity * (q.product_id.weight or 0.0) for q in quants)
        bruto = sum(registrados.mapped('peso_bruto_registrado'))
        tara_conos = sum(q.cantidad_conos * q.tara_cono for q in registrados)
        tara_bolsa = self.package_type_id.base_weight or 0.0
        return max(bruto - tara_conos - tara_bolsa, 0.0)
