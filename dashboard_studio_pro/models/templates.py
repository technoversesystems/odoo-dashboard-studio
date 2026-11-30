"""Ready-made dashboards. A template is offered when its main model exists; items whose model or fields are missing are skipped."""
from odoo import _, api, fields, models
from odoo.exceptions import UserError

OPEN_SO = "[('state', '=', 'sale')]"
POSTED_INV = "[('move_type', '=', 'out_invoice'), ('state', '=', 'posted')]"

TEMPLATES = {
    'contacts': {'name': 'Contacts overview', 'model': 'res.partner', 'theme': 'ocean', 'items': [
        {'name': 'Contacts', 'chart_type': 'kpi', 'model': 'res.partner', 'width': '4', 'date': 'create_date'},
        {'name': 'Companies', 'chart_type': 'kpi', 'model': 'res.partner', 'domain': "[('is_company', '=', True)]", 'width': '4', 'color': '#0e9384'},
        {'name': 'New this period', 'chart_type': 'kpi', 'model': 'res.partner', 'width': '4', 'color': '#7c3aed', 'date': 'create_date',
         'trend': 'create_date'},
        {'name': 'Contacts by country', 'chart_type': 'hbar', 'model': 'res.partner', 'groupby': 'country_id', 'width': '8'},
        {'name': 'Companies vs people', 'chart_type': 'donut', 'model': 'res.partner', 'groupby': 'is_company', 'width': '4'},
        {'name': 'New contacts per month', 'chart_type': 'area', 'model': 'res.partner', 'groupby': 'create_date', 'width': '12', 'limit': 12},
    ]},
    'sales': {'name': 'Sales', 'model': 'sale.order', 'theme': 'ocean', 'items': [
        {'name': 'Revenue', 'chart_type': 'kpi', 'model': 'sale.order', 'agg': 'sum', 'measure': 'amount_untaxed', 'domain': OPEN_SO,
         'date': 'date_order', 'trend': 'date_order', 'width': '3'},
        {'name': 'Confirmed orders', 'chart_type': 'kpi', 'model': 'sale.order', 'domain': OPEN_SO, 'date': 'date_order', 'width': '3', 'color': '#0e9384'},
        {'name': 'Average order', 'chart_type': 'kpi', 'model': 'sale.order', 'agg': 'sum', 'measure': 'amount_untaxed', 'formula': 'a / b',
         'domain': OPEN_SO, 'date': 'date_order', 'width': '3', 'color': '#7c3aed'},
        {'name': 'Open quotations', 'chart_type': 'kpi', 'model': 'sale.order', 'domain': "[('state', 'in', ['draft', 'sent'])]", 'width': '3',
         'color': '#f59e0b'},
        {'name': 'Revenue per month', 'chart_type': 'area', 'model': 'sale.order', 'agg': 'sum', 'measure': 'amount_untaxed', 'groupby': 'date_order',
         'domain': OPEN_SO, 'width': '8', 'limit': 12},
        {'name': 'Sales by salesperson', 'chart_type': 'donut', 'model': 'sale.order', 'agg': 'sum', 'measure': 'amount_untaxed', 'groupby': 'user_id',
         'domain': OPEN_SO, 'date': 'date_order', 'width': '4'},
        {'name': 'Top customers', 'chart_type': 'hbar', 'model': 'sale.order', 'agg': 'sum', 'measure': 'amount_untaxed', 'groupby': 'partner_id',
         'domain': OPEN_SO, 'date': 'date_order', 'width': '6'},
        {'name': 'Top products', 'chart_type': 'table', 'model': 'sale.order.line', 'agg': 'sum', 'measure': 'price_subtotal', 'groupby': 'product_id',
         'domain': "[('state', '=', 'sale')]", 'width': '6'},
    ]},
    'crm': {'name': 'CRM pipeline', 'model': 'crm.lead', 'theme': 'berry', 'items': [
        {'name': 'Open opportunities', 'chart_type': 'kpi', 'model': 'crm.lead', 'domain': "[('type', '=', 'opportunity')]", 'width': '4'},
        {'name': 'Expected revenue', 'chart_type': 'kpi', 'model': 'crm.lead', 'agg': 'sum', 'measure': 'expected_revenue',
         'domain': "[('type', '=', 'opportunity')]", 'width': '4', 'color': '#7c3aed'},
        {'name': 'New leads', 'chart_type': 'kpi', 'model': 'crm.lead', 'date': 'create_date', 'trend': 'create_date', 'width': '4', 'color': '#db2777'},
        {'name': 'Pipeline by stage', 'chart_type': 'bar', 'model': 'crm.lead', 'agg': 'sum', 'measure': 'expected_revenue', 'groupby': 'stage_id',
         'domain': "[('type', '=', 'opportunity')]", 'width': '8'},
        {'name': 'Leads by source', 'chart_type': 'donut', 'model': 'crm.lead', 'groupby': 'source_id', 'date': 'create_date', 'width': '4'},
        {'name': 'Opportunities by salesperson', 'chart_type': 'table', 'model': 'crm.lead', 'groupby': 'user_id',
         'domain': "[('type', '=', 'opportunity')]", 'width': '6'},
        {'name': 'New leads per month', 'chart_type': 'line', 'model': 'crm.lead', 'groupby': 'create_date', 'width': '6', 'limit': 12},
    ]},
    'inventory': {'name': 'Inventory', 'model': 'stock.picking', 'theme': 'forest', 'items': [
        {'name': 'Late transfers', 'chart_type': 'kpi', 'model': 'stock.picking', 'width': '4', 'color': '#dc2626',
         'domain': "[('state', 'in', ['confirmed', 'waiting', 'assigned']), ('scheduled_date', '<', context_today().strftime('%Y-%m-%d'))]"},
        {'name': 'Ready to process', 'chart_type': 'kpi', 'model': 'stock.picking', 'domain': "[('state', '=', 'assigned')]", 'width': '4'},
        {'name': 'Done this period', 'chart_type': 'kpi', 'model': 'stock.picking', 'domain': "[('state', '=', 'done')]", 'date': 'date_done',
         'trend': 'date_done', 'width': '4', 'color': '#0e9384'},
        {'name': 'Transfers by type', 'chart_type': 'donut', 'model': 'stock.picking', 'groupby': 'picking_type_id', 'date': 'scheduled_date', 'width': '4'},
        {'name': 'Transfers per month', 'chart_type': 'bar', 'model': 'stock.picking', 'groupby': 'scheduled_date', 'width': '8', 'limit': 12},
        {'name': 'Stock on hand by product', 'chart_type': 'hbar', 'model': 'stock.quant', 'agg': 'sum', 'measure': 'quantity', 'groupby': 'product_id',
         'domain': "[('location_id.usage', '=', 'internal')]", 'width': '12'},
    ]},
    'accounting': {'name': 'Invoicing', 'model': 'account.move', 'theme': 'ocean', 'items': [
        {'name': 'Invoiced', 'chart_type': 'kpi', 'model': 'account.move', 'agg': 'sum', 'measure': 'amount_untaxed_signed', 'domain': POSTED_INV,
         'date': 'invoice_date', 'trend': 'invoice_date', 'width': '4'},
        {'name': 'Still to collect', 'chart_type': 'kpi', 'model': 'account.move', 'agg': 'sum', 'measure': 'amount_residual_signed',
         'domain': "[('move_type', '=', 'out_invoice'), ('state', '=', 'posted'), ('payment_state', 'in', ['not_paid', 'partial'])]",
         'width': '4', 'color': '#f59e0b'},
        {'name': 'Customer invoices', 'chart_type': 'kpi', 'model': 'account.move', 'domain': POSTED_INV, 'date': 'invoice_date', 'width': '4',
         'color': '#7c3aed'},
        {'name': 'Invoiced per month', 'chart_type': 'area', 'model': 'account.move', 'agg': 'sum', 'measure': 'amount_untaxed_signed',
         'groupby': 'invoice_date', 'domain': POSTED_INV, 'width': '8', 'limit': 12},
        {'name': 'Payment status', 'chart_type': 'donut', 'model': 'account.move', 'groupby': 'payment_state', 'domain': POSTED_INV, 'width': '4'},
        {'name': 'Top customers', 'chart_type': 'hbar', 'model': 'account.move', 'agg': 'sum', 'measure': 'amount_untaxed_signed',
         'groupby': 'partner_id', 'domain': POSTED_INV, 'date': 'invoice_date', 'width': '12'},
    ]},
    'hr': {'name': 'Employees', 'model': 'hr.employee', 'theme': 'sunset', 'items': [
        {'name': 'Employees', 'chart_type': 'kpi', 'model': 'hr.employee', 'width': '4'},
        {'name': 'Departments', 'chart_type': 'kpi', 'model': 'hr.department', 'width': '4', 'color': '#0e9384'},
        {'name': 'Joined this period', 'chart_type': 'kpi', 'model': 'hr.employee', 'date': 'create_date', 'trend': 'create_date', 'width': '4',
         'color': '#7c3aed'},
        {'name': 'Employees by department', 'chart_type': 'hbar', 'model': 'hr.employee', 'groupby': 'department_id', 'width': '8'},
        {'name': 'Employees by job', 'chart_type': 'donut', 'model': 'hr.employee', 'groupby': 'job_id', 'width': '4'},
        {'name': 'Time off by type', 'chart_type': 'table', 'model': 'hr.leave', 'agg': 'sum', 'measure': 'number_of_days', 'groupby': 'holiday_status_id',
         'domain': "[('state', '=', 'validate')]", 'date': 'request_date_from', 'width': '12'},
    ]},
}


class DspTemplateWizard(models.TransientModel):
    _name = 'dsp.template.wizard'
    _description = 'Add a ready-made dashboard'

    @api.model
    def _template_selection(self):
        return [(k, t['name']) for k, t in TEMPLATES.items() if t['model'] in self.env]

    template = fields.Selection('_template_selection', required=True, string='Dashboard')

    @api.model
    def _build(self, key):
        t = TEMPLATES.get(key)
        if not t or t['model'] not in self.env:
            raise UserError(_('This ready-made dashboard needs an app that is not installed.'))
        IrModel, Fields = self.env['ir.model'], self.env['ir.model.fields']

        def fld(model, name):
            return Fields._get(model, name) if name and name in self.env[model]._fields else Fields

        items = []
        for seq, it in enumerate(t['items'], 1):
            model = it['model']
            if model not in self.env:
                continue
            need = [n for n in (it.get('measure'), it.get('groupby'), it.get('date'), it.get('trend')) if n]
            if any(n not in self.env[model]._fields or not self.env[model]._fields[n].store for n in need):
                continue
            items.append((0, 0, {
                'name': it['name'], 'sequence': seq, 'chart_type': it['chart_type'], 'model_id': IrModel._get(model).id,
                'aggregation': it.get('agg', 'count'), 'measure_field_id': fld(model, it.get('measure')).id,
                'groupby_field_id': fld(model, it.get('groupby')).id, 'date_interval': it.get('interval', 'month'),
                'date_field_id': fld(model, it.get('date')).id, 'trend_field_id': fld(model, it.get('trend')).id,
                'trend_period': 'month', 'formula': it.get('formula'), 'aggregation2': 'count',
                'domain': it.get('domain', '[]'), 'limit': it.get('limit', 10), 'color': it.get('color', '#1d4ed8'),
                'width': it.get('width', '4'), 'height': it.get('height', 'm'),
            }))
        return self.env['dsp.dashboard'].create({'name': t['name'], 'theme': t.get('theme', 'ocean'), 'item_ids': items})

    def action_create(self):
        self.ensure_one()
        return self._build(self.template).action_open()
