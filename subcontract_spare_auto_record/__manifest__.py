{
    'name': 'Subcontracting: spare components + auto-register production',
    'version': '18.0.1.2.1',
    'category': 'Manufacturing/Subcontracting',
    'summary': 'Send 5% extra components to the subcontractor and auto-register the subcontracting production when the receipt is created, return unused components in draft, and send the raw material of each purchase in a single resupply transfer',
    'depends': ['purchase', 'mrp_subcontracting', 'flt_stock_extended'],
    'data': [
        'data/ir_config_parameter.xml',
        'views/stock_picking_views.xml',
    ],
    'license': 'LGPL-3',
    'installable': True,
    'application': False,
}
