# -*- coding: utf-8 -*-
from odoo import api, models, fields
from odoo.exceptions import UserError
from odoo.tools import float_compare, float_is_zero

class StockQuantPackage(models.Model):
    _inherit = 'stock.quant.package'

    # Odoo no permite archivar paquetes: al archivar se lleva su stock a cero y se guarda el contenido
    active = fields.Boolean(string="Activo", default=True)
    archived_content = fields.Json(string="Contenido al archivar", copy=False)
    archived_from_line = fields.Boolean(
        string="Anulado desde su línea", copy=False,
        help="El paquete se anuló desde la línea que lo creó (recepción, desglose o empacado): "
             "su contenido volvió a quedar disponible y no se puede restaurar.")
    archived_summary = fields.Char(string="Contenido archivado", compute='_compute_archived_summary')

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

    def _get_kg_bruto_unidades(self):
        """Kg bruto de un paquete de producto en unidades (avíos), para la etiqueta.

        La cantidad del quant son unidades, así que el kg sale del kg bruto pesado
        en la balanza. Los paquetes sin kg bruto registrado usan el peso unitario
        del producto.
        """
        self.ensure_one()
        quants = self.quant_ids
        registrados = quants.filtered('peso_bruto_registrado')
        if not registrados:
            return sum(q.quantity * (q.product_id.weight or 0.0) for q in quants)
        return sum(registrados.mapped('peso_bruto_registrado'))


    # -------------------------------------------------------------------------
    # Archivado
    # -------------------------------------------------------------------------
    @api.depends('archived_content')
    def _compute_archived_summary(self):
        for package in self:
            content = package.archived_content or []
            if not content:
                package.archived_summary = False
                continue
            qty = sum(item.get('quantity', 0.0) for item in content)
            conos = sum(item.get('cantidad_conos', 0) for item in content)
            bruto = sum(item.get('peso_bruto_registrado', 0.0) for item in content)
            package.archived_summary = "Neto %.3f · %s conos · Kg bruto %.3f" % (qty, conos, bruto)

    def _get_internal_quants(self):
        self.ensure_one()
        return self.quant_ids.filtered(
            lambda q: q.location_id.usage == 'internal'
            and not float_is_zero(q.quantity, precision_rounding=q.product_uom_id.rounding)
        )

    def _apply_package_adjustment(self, quants):
        """Aplica el ajuste de inventario de los quants del paquete."""
        quants = quants.with_context(inventory_name="Archivado de paquete")
        # Si devuelve una acción es un asistente y el ajuste no se aplicó
        if quants and quants.action_apply_inventory():
            raise UserError("El ajuste de inventario del paquete requiere confirmación manual.")

    def _check_can_archive(self):
        for package in self:
            for quant in package.quant_ids:
                if float_compare(quant.reserved_quantity, 0.0,
                                 precision_rounding=quant.product_uom_id.rounding) > 0:
                    raise UserError(
                        "El paquete %s está reservado en un traslado. Quítelo del traslado antes de archivarlo."
                        % package.name)
            pending_reception = self.env['stock.move.line'].search_count([
                ('result_package_id', '=', package.id),
                ('picking_type_code', '=', 'incoming'),
                ('state', 'not in', ('done', 'cancel')),
            ])
            if pending_reception and not self.env.context.get('flt_archive_from_line'):
                raise UserError(
                    "El paquete %s pertenece a una recepción sin validar. "
                    "Archívelo desde la línea de la recepción." % package.name)

    def _archive_packages(self, save_content=True):
        """Lleva a cero el stock interno de los paquetes y los archiva.

        Con save_content se guarda lo que contenían para restaurarlo al desarchivar. Sin él,
        el paquete queda anulado: lo usa la línea que lo creó cuando su contenido vuelve a
        estar disponible por otro lado y restaurarlo lo duplicaría.
        """
        packages = self.filtered('active')
        packages._check_can_archive()
        for package in packages:
            quants = package._get_internal_quants()
            content = [{
                'product_id': quant.product_id.id,
                'location_id': quant.location_id.id,
                'lot_id': quant.lot_id.id or False,
                'owner_id': quant.owner_id.id or False,
                'quantity': quant.quantity,
                'cantidad_conos': quant.cantidad_conos,
                'tara_cono': quant.tara_cono,
                'peso_bruto_registrado': quant.peso_bruto_registrado,
            } for quant in quants]
            for quant in quants:
                quant.write({
                    'cantidad_conos': 0,
                    'tara_cono': 0.0,
                    'peso_bruto_registrado': 0.0,
                    'inventory_quantity': 0.0,
                })
            package._apply_package_adjustment(quants)
            package.write({
                'archived_content': content if save_content else False,
                'archived_from_line': not save_content,
            })
        if packages:
            super(StockQuantPackage, packages).action_archive()
            # Elimina los quants que quedaron en cero para que no aparezcan en el contenido del paquete
            self.env['stock.quant']._quant_tasks()

    def _restore_archived_content(self):
        """Devuelve al paquete el contenido que tenía al archivarse."""
        Quant = self.env['stock.quant']
        for package in self:
            quants = Quant.browse()
            for item in package.archived_content or []:
                product = self.env['product.product'].browse(item['product_id']).exists()
                location = self.env['stock.location'].browse(item['location_id']).exists()
                if not product or not location or not location.active or location.usage != 'internal':
                    raise UserError(
                        "No se puede restaurar el contenido del paquete %s: su producto o ubicación "
                        "ya no está disponible." % package.name)
                lot = self.env['stock.lot'].browse(item.get('lot_id') or [])
                owner = self.env['res.partner'].browse(item.get('owner_id') or [])
                quant = Quant._gather(product, location, lot_id=lot or None, package_id=package,
                                      owner_id=owner or None, strict=True)[:1]
                if not quant:
                    quant = Quant.with_context(inventory_mode=True).create({
                        'product_id': product.id,
                        'location_id': location.id,
                        'package_id': package.id,
                        'lot_id': lot.id,
                        'owner_id': owner.id,
                    })
                quant.write({
                    'cantidad_conos': quant.cantidad_conos + (item.get('cantidad_conos') or 0),
                    'tara_cono': item.get('tara_cono') or quant.tara_cono,
                    'peso_bruto_registrado': quant.peso_bruto_registrado + (item.get('peso_bruto_registrado') or 0.0),
                    'inventory_quantity': quant.quantity + (item.get('quantity') or 0.0),
                })
                quants |= quant
            package._apply_package_adjustment(quants)
            package.archived_content = False

    def action_archive(self):
        # También lo usa la acción «Archivar» del menú de la lista
        self._archive_packages(save_content=True)
        return True

    def action_unarchive(self):
        voided = self.filtered(lambda p: not p.active and p.archived_from_line)
        if voided:
            raise UserError(
                "Los paquetes %s se anularon desde su línea y su contenido ya se volvió a usar: "
                "no se pueden desarchivar." % ", ".join(voided.mapped('name')))
        to_restore = self.filtered(lambda p: not p.active and p.archived_content)
        res = super().action_unarchive()
        to_restore._restore_archived_content()
        return res
