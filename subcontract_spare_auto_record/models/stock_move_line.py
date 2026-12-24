# -*- coding: utf-8 -*-
from odoo import models


class StockMoveLine(models.Model):
    _inherit = 'stock.move.line'

    def _get_package_values(self):
        # El sobrante es solo una parte del paquete enviado al taller: no se cargan
        # los pesos del paquete completo, que pisarían la cantidad a devolver.
        if self.picking_id._is_subcontract_unused_return():
            return {}
        return super()._get_package_values()
