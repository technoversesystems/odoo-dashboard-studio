from datetime import date, datetime, time

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools.safe_eval import safe_eval


class DspKpi(models.Model):
    _name = 'dsp.kpi'
    _description = 'Dashboard KPI'
    _parent_store = True
    _order = 'sequence, name'

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    parent_id = fields.Many2one('dsp.kpi', 'Parent KPI', ondelete='cascade', index=True)
    parent_path = fields.Char(index=True)
    child_ids = fields.One2many('dsp.kpi', 'parent_id', 'Child KPIs')
    mode = fields.Selection([('model', 'From Odoo data'), ('children', 'From child KPIs'), ('manual', 'Entered manually')],
                            default='model', required=True)
    children_op = fields.Selection([('sum', 'Sum'), ('avg', 'Average')], 'Combine children', default='sum')
    model_id = fields.Many2one('ir.model', 'Data from', ondelete='cascade', domain=[('transient', '=', False), ('abstract', '=', False)])
    model_name = fields.Char(related='model_id.model')
    aggregation = fields.Selection([('count', 'Count of records'), ('sum', 'Sum'), ('avg', 'Average'), ('min', 'Minimum'), ('max', 'Maximum')],
                                   default='count', required=True)
    measure_field_id = fields.Many2one('ir.model.fields', 'Measure', ondelete='cascade',
                                       domain="[('model_id', '=', model_id), ('ttype', 'in', ('integer', 'float', 'monetary')), ('store', '=', True)]")
    date_field_id = fields.Many2one('ir.model.fields', 'Date field', ondelete='set null',
                                    domain="[('model_id', '=', model_id), ('ttype', 'in', ('date', 'datetime')), ('store', '=', True)]")
    domain = fields.Char('Filter', default='[]')
    period = fields.Selection([('month', 'Month'), ('quarter', 'Quarter'), ('year', 'Year')], default='month', required=True)
    target = fields.Float()
    higher_is_better = fields.Boolean(default=True)
    value = fields.Float(readonly=False)
    achievement = fields.Float('Achievement %', compute='_compute_achievement')
    last_run = fields.Datetime(readonly=True)
    user_id = fields.Many2one('res.users', 'Owner', default=lambda self: self.env.user)
    value_ids = fields.One2many('dsp.kpi.value', 'kpi_id', 'History')

    @api.depends('value', 'target', 'higher_is_better')
    def _compute_achievement(self):
        for k in self:
            if not k.target:
                k.achievement = 0
            elif k.higher_is_better:
                k.achievement = k.value / k.target * 100
            else:
                k.achievement = (k.target / k.value * 100) if k.value else 100

    @api.constrains('parent_id')
    def _check_parent(self):
        if (self._has_cycle() if hasattr(self, '_has_cycle') else not self._check_recursion()):
            raise ValidationError(_('A KPI cannot be its own parent.'))

    @api.constrains('mode', 'model_id', 'aggregation', 'measure_field_id')
    def _check_mode(self):
        for k in self.filtered(lambda k: k.mode == 'model'):
            if not k.model_id:
                raise ValidationError(_('Choose where the data of KPI "%s" comes from.', k.name))
            if k.aggregation != 'count' and not k.measure_field_id:
                raise ValidationError(_('Choose a measure for KPI "%s".', k.name))

    def _kpi_range(self, today):
        start = {'month': today.replace(day=1), 'quarter': date(today.year, (today.month - 1) // 3 * 3 + 1, 1),
                 'year': date(today.year, 1, 1)}[self.period]
        end = start + {'month': relativedelta(months=1), 'quarter': relativedelta(months=3), 'year': relativedelta(years=1)}[self.period]
        return start, end - relativedelta(days=1)

    def _kpi_value(self, today):
        if self.mode == 'manual':
            return self.value
        if self.mode == 'children':
            vals = [c._kpi_compute(today) for c in self.child_ids.filtered('active')]
            if not vals:
                return 0
            return sum(vals) / len(vals) if self.children_op == 'avg' else sum(vals)
        Model = self.env[self.model_name]
        try:
            dom = list(safe_eval(self.domain or '[]', {'uid': self.env.uid}))
        except Exception as e:
            raise UserError(_('The filter of KPI "%(kpi)s" is not valid: %(error)s', kpi=self.name, error=e))
        if self.date_field_id:
            a, b = self._kpi_range(today)
            f = self.date_field_id
            if f.ttype == 'datetime':
                a, b = datetime.combine(a, time.min), datetime.combine(b, time.max)
            dom += [(f.name, '>=', a), (f.name, '<=', b)]
        if self.aggregation == 'count':
            return Model.search_count(dom)
        agg = '%s:%s' % (self.measure_field_id.name, self.aggregation)
        item = self.env['dsp.item']
        return item._dsp_rg(Model, dom, [], [agg])[0][0] or 0

    def _kpi_compute(self, today):
        self.ensure_one()
        value = self._kpi_value(today)
        start = self._kpi_range(today)[0]
        line = self.value_ids.filtered(lambda v: v.date == start)
        if line:
            line.write({'value': value, 'target': self.target})
        else:
            self.env['dsp.kpi.value'].create({'kpi_id': self.id, 'date': start, 'value': value, 'target': self.target})
        self.write({'value': value, 'last_run': fields.Datetime.now()})
        return value

    def action_compute(self):
        today = fields.Date.context_today(self)
        for k in self:
            k._kpi_compute(today)
        return True

    @api.model
    def _cron_compute(self):
        # roots compute their children recursively
        for k in self.search([('parent_id', '=', False)]):
            try:
                with self.env.cr.savepoint():
                    k.action_compute()
                    for c in k.child_ids.filtered(lambda c: c.mode != 'children'):
                        c.action_compute()
            except Exception:  # noqa: BLE001 - one broken KPI must not stop the others
                continue


class DspKpiValue(models.Model):
    _name = 'dsp.kpi.value'
    _description = 'KPI history'
    _order = 'date desc'

    kpi_id = fields.Many2one('dsp.kpi', required=True, ondelete='cascade', index=True)
    date = fields.Date('Period start', required=True)
    value = fields.Float()
    target = fields.Float()
