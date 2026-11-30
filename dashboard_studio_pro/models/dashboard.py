"""Dashboards and their items. Item data is read with the user's own access rights (record rules apply)."""
import calendar
import re

import psycopg2
from datetime import date, datetime, time

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models, release
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools.safe_eval import datetime as safe_datetime, safe_eval

NUMERIC = ('integer', 'float', 'monetary')
GROUPABLE = ('many2one', 'selection', 'char', 'boolean', 'date', 'datetime', 'integer')
DATE_PRESETS = [('all', 'All time'), ('today', 'Today'), ('7d', 'Last 7 days'), ('30d', 'Last 30 days'), ('month', 'This month'),
                ('last_month', 'Last month'), ('quarter', 'This quarter'), ('year', 'This year'), ('last_year', 'Last year'), ('custom', 'Custom range')]


def date_range(preset, today, start=None, end=None):
    """(start, end) dates for a preset, or None for all time."""
    if preset == 'today':
        return today, today
    if preset == '7d':
        return today - relativedelta(days=6), today
    if preset == '30d':
        return today - relativedelta(days=29), today
    if preset == 'month':
        return today.replace(day=1), today
    if preset == 'last_month':
        first = today.replace(day=1)
        return first - relativedelta(months=1), first - relativedelta(days=1)
    if preset == 'quarter':
        return date(today.year, (today.month - 1) // 3 * 3 + 1, 1), today
    if preset == 'year':
        return date(today.year, 1, 1), today
    if preset == 'last_year':
        return date(today.year - 1, 1, 1), date(today.year - 1, 12, 31)
    if preset == 'custom' and start and end:
        return fields.Date.to_date(start), fields.Date.to_date(end)
    return None




class DspDashboard(models.Model):
    _name = 'dsp.dashboard'
    _description = 'Dashboard'
    _order = 'sequence, name'

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    description = fields.Text(translate=True)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one('res.company', default=lambda s: s.env.company)
    item_ids = fields.One2many('dsp.item', 'dashboard_id', 'Items', copy=True)
    item_count = fields.Integer(compute='_compute_item_count')
    date_preset = fields.Selection(DATE_PRESETS[:-1], 'Default period', default='all', required=True)
    auto_refresh = fields.Selection([('0', 'Off'), ('60', 'Every minute'), ('300', 'Every 5 minutes'), ('900', 'Every 15 minutes')],
                                    default='0', required=True)
    filter_ids = fields.One2many('dsp.filter', 'dashboard_id', 'Filters', copy=True)
    theme = fields.Selection([('ocean', 'Ocean blue'), ('sunset', 'Sunset'), ('forest', 'Forest'), ('berry', 'Berry'), ('mono', 'Graphite')],
                             default='ocean', required=True, help='Colours used by pie, donut and multi-colour charts.')

    @api.depends('item_ids')
    def _compute_item_count(self):
        for d in self:
            d.item_count = len(d.item_ids)

    @api.model
    def dsp_list(self):
        return [{'id': d.id, 'name': d.name} for d in self.search([])]

    def dsp_data(self, options=None):
        self.ensure_one()
        opts = dict(options or {})
        opts.setdefault('preset', self.date_preset)
        return {'id': self.id, 'name': self.name, 'description': self.description or '', 'theme': self.theme,
                'preset': opts['preset'], 'presets': DATE_PRESETS, 'auto_refresh': int(self.auto_refresh),
                'designer': self.env.user.has_group('dashboard_studio_pro.group_dsp_manager'),
                'filters': [f._dsp_filter_info() for f in self.filter_ids.sorted('sequence')],
                'items': [item._dsp_data(opts) for item in self.item_ids.sorted('sequence')]}

    def dsp_save_layout(self, layout):
        """layout: [{id, width, height}] in display order. Runs with the user's rights (designers only)."""
        self.ensure_one()
        widths, heights = {'3', '4', '6', '8', '12'}, {'s', 'm', 'l'}
        items = {i.id: i for i in self.item_ids}
        for seq, row in enumerate(layout or [], 1):
            item = items.get(int(row.get('id', 0)))
            if not item:
                continue
            vals = {'sequence': seq}
            if str(row.get('width')) in widths:
                vals['width'] = str(row['width'])
            if row.get('height') in heights:
                vals['height'] = row['height']
            item.write(vals)
        return True

    def action_open(self):
        self.ensure_one()
        return {'type': 'ir.actions.client', 'tag': 'dsp_dashboard', 'name': self.name, 'params': {'dashboard_id': self.id}}


class DspItem(models.Model):
    _name = 'dsp.item'
    _description = 'Dashboard Item'
    _order = 'sequence, id'

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    dashboard_id = fields.Many2one('dsp.dashboard', required=True, ondelete='cascade', index=True)
    chart_type = fields.Selection([('kpi', 'KPI number'), ('gauge', 'Gauge (vs target)'), ('bar', 'Bar chart'), ('hbar', 'Horizontal bar'),
                                   ('line', 'Line chart'), ('area', 'Area chart'), ('pie', 'Pie chart'), ('donut', 'Donut chart'), ('table', 'Table')],
                                  default='bar', required=True)
    target = fields.Float('Target', help='Goal shown by the gauge.')
    prefix = fields.Char(help='Shown before the number, e.g. $')
    suffix = fields.Char(help='Shown after the number, e.g. h or %')
    trend_field_id = fields.Many2one('ir.model.fields', 'Compare by date', ondelete='set null',
                                     domain="[('model_id', '=', model_id), ('ttype', 'in', ('date', 'datetime')), ('store', '=', True)]",
                                     help='KPI: compare this period with the previous one using this date.')
    date_field_id = fields.Many2one('ir.model.fields', 'Period date field', ondelete='set null',
                                    domain="[('model_id', '=', model_id), ('ttype', 'in', ('date', 'datetime')), ('store', '=', True)]",
                                    help='The dashboard period filter (This month, Last 30 days...) applies to this date. Empty = always all time.')
    trend_period = fields.Selection([('week', 'This week vs last week'), ('month', 'This month vs last month'),
                                     ('quarter', 'This quarter vs last quarter'), ('year', 'This year vs last year')], default='month')
    source = fields.Selection([('model', 'Odoo data'), ('sql', 'SQL query')], default='model', required=True)
    sql_query = fields.Text('SQL query', help='Read-only SELECT (or WITH ... SELECT). First column = label, second = value. '
                                              'KPIs and gauges use the first value. You may use %(date_from)s, %(date_to)s, '
                                              '%(uid)s and %(company_id)s; write %% for a literal percent sign. '
                                              'SQL ignores record rules, so only Settings administrators can save it.')
    aggregation2 = fields.Selection([('count', 'Count of records'), ('sum', 'Sum'), ('avg', 'Average'), ('min', 'Minimum'), ('max', 'Maximum')],
                                    'Second value', default='count')
    measure2_field_id = fields.Many2one('ir.model.fields', 'Second measure', ondelete='cascade',
                                        domain="[('model_id', '=', model_id), ('ttype', 'in', ('integer', 'float', 'monetary')), ('store', '=', True)]")
    formula = fields.Char(help='Optional. "a" is the first value, "b" the second one, e.g.  a / b  (average order value) or  a / b * 100.')
    model_id = fields.Many2one('ir.model', 'Data from', ondelete='cascade',
                               domain=[('transient', '=', False), ('abstract', '=', False)])
    model_name = fields.Char(related='model_id.model', store=True)
    aggregation = fields.Selection([('count', 'Count of records'), ('sum', 'Sum'), ('avg', 'Average'), ('min', 'Minimum'), ('max', 'Maximum')],
                                   default='count', required=True)
    measure_field_id = fields.Many2one('ir.model.fields', 'Measure', ondelete='cascade',
                                       domain="[('model_id', '=', model_id), ('ttype', 'in', ('integer', 'float', 'monetary')), ('store', '=', True)]")
    groupby_field_id = fields.Many2one('ir.model.fields', 'Group by', ondelete='cascade',
                                       domain="[('model_id', '=', model_id), ('ttype', 'in', ('many2one', 'selection', 'char', 'boolean', 'date', 'datetime', 'integer')), ('store', '=', True)]")
    groupby_type = fields.Selection(related='groupby_field_id.ttype')
    date_interval = fields.Selection([('day', 'Day'), ('week', 'Week'), ('month', 'Month'), ('quarter', 'Quarter'), ('year', 'Year')],
                                     default='month', required=True)
    domain = fields.Char('Filter', default='[]')
    limit = fields.Integer('Max groups', default=10, help='Only the biggest groups are shown (dates are always in time order). 0 = all.')
    color = fields.Char(default='#1d4ed8')
    width = fields.Selection([('3', 'Quarter'), ('4', 'Third'), ('6', 'Half'), ('8', 'Two thirds'), ('12', 'Full width')], default='4', required=True)
    height = fields.Selection([('s', 'Small'), ('m', 'Medium'), ('l', 'Large')], default='m', required=True)

    def _dsp_sql_rights(self, vals_list):
        # SQL bypasses record rules: only Settings administrators may add or change it
        if any(v.get('source') == 'sql' or 'sql_query' in v for v in vals_list)                 and not self.env.su and not self.env.user.has_group('base.group_system'):
            raise AccessError(_('Only Settings administrators can save SQL items.'))

    @api.model_create_multi
    def create(self, vals_list):
        self._dsp_sql_rights(vals_list)
        return super().create(vals_list)

    def write(self, vals):
        self._dsp_sql_rights([vals])
        return super().write(vals)

    @api.constrains('source', 'sql_query', 'model_id')
    def _check_source(self):
        for item in self:
            if item.source == 'sql':
                item._dsp_check_sql(item.sql_query)
            elif not item.model_id:
                raise ValidationError(_('Choose where the data of "%s" comes from.', item.name))

    @api.constrains('formula')
    def _check_formula(self):
        for item in self.filtered('formula'):
            if not re.fullmatch(r'[\sab0-9.+\-*/()]+', item.formula):
                raise ValidationError(_('The formula may only use a, b, numbers, + - * / and brackets.'))

    @api.constrains('aggregation', 'measure_field_id')
    def _check_measure(self):
        for item in self.filtered(lambda i: i.source == 'model'):
            if item.aggregation != 'count' and not item.measure_field_id:
                raise ValidationError(_('Choose a measure field for "%s", or use "Count of records".', item.name))
            if item.measure_field_id and item.measure_field_id.ttype not in NUMERIC:
                raise ValidationError(_('The measure of "%s" must be a number field.', item.name))

    @api.onchange('model_id')
    def _onchange_model_id(self):
        self.measure_field_id = False
        self.groupby_field_id = False
        self.domain = '[]'

    # ---------------------------------------------------------------- data
    def _dsp_domain(self):
        ctx = {'uid': self.env.uid, 'user': self.env.user, 'datetime': safe_datetime,
               'context_today': lambda: fields.Date.context_today(self)}
        try:
            dom = safe_eval(self.domain or '[]', ctx)
        except Exception as e:
            raise UserError(_('The filter of "%(item)s" is not valid: %(error)s', item=self.name, error=e))
        return list(dom)

    def _dsp_aggregates(self):
        aggs = [self._dsp_aggregate()]
        if self.formula:
            aggs.append('__count' if self.aggregation2 == 'count' or not self.measure2_field_id
                        else '%s:%s' % (self.measure2_field_id.name, self.aggregation2))
        return aggs

    def _dsp_apply(self, vals):
        a = vals[0] or 0
        if not self.formula:
            return a
        try:
            return round(safe_eval(self.formula, {'a': a, 'b': (vals[1] if len(vals) > 1 else 0) or 0}), 2)
        except ZeroDivisionError:
            return 0

    def _dsp_rg(self, Model, domain, groupby, aggs, order=None):
        """Grouped totals as [(key..., value...)] on every Odoo version (17+ has _read_group, older ones read_group)."""
        if release.version_info[0] >= 17:
            return Model._read_group(domain, groupby, aggs, order=order)
        specs = [a for a in aggs if a != '__count']
        rows = Model.read_group(domain, specs or ['id'], groupby, lazy=False, orderby=order or False)
        out = []
        for row in rows:
            keys = []
            for gb in groupby:
                fname = gb.split(':')[0]
                value = row.get(gb)
                f = Model._fields[fname]
                if f.type == 'many2one':
                    value = self.env[f.comodel_name].browse(value[0]) if value else self.env[f.comodel_name]
                elif f.type in ('date', 'datetime'):
                    rng = (row.get('__range') or {}).get(gb) or {}
                    start = rng.get('from')
                    if not start:
                        start = next((d[2] for d in row.get('__domain', []) if isinstance(d, (list, tuple)) and d[0] == fname and d[1] == '>='), None)
                    value = fields.Date.to_date(str(start)[:10]) if start else False
                keys.append(value)
            vals = [row.get('__count', 0) if a == '__count' else row.get(a.split(':')[0]) for a in aggs]
            out.append(tuple(keys + vals))
        return out

    def _dsp_total(self, Model, domain):
        return self._dsp_apply(self._dsp_rg(Model, domain, [], self._dsp_aggregates())[0])

    # ---------------------------------------------------------------- SQL source
    FORBIDDEN = re.compile(r'\b(insert|update|delete|drop|alter|create|truncate|grant|revoke|copy|vacuum|lock|comment|'
                           r'call|do|execute|prepare|refresh|reindex|cluster|listen|notify|set|reset|security|pg_sleep|'
                           r'pg_read|pg_write|lo_import|lo_export|dblink)\b', re.I)

    def _dsp_check_sql(self, query):
        q = (query or '').strip().rstrip(';').strip()
        if not re.match(r'(?is)^(select|with)\b', q):
            raise ValidationError(_('The SQL query must start with SELECT or WITH.'))
        if ';' in q:
            raise ValidationError(_('Only one SQL statement is allowed.'))
        bad = self.FORBIDDEN.search(re.sub(r"'(?:[^']|'')*'", "''", q))
        if bad:
            raise ValidationError(_('"%s" is not allowed in a dashboard query (read-only SELECT only).', bad.group(0)))
        return q

    def _dsp_sql_rows(self, query, params):
        sql = 'SELECT * FROM (%s) AS dsp_q LIMIT 500' % query
        with self.env.registry.cursor() as cr:
            if type(cr).__name__ != 'TestCursor':  # real requests: a separate, read-only transaction
                cr.execute('SET TRANSACTION READ ONLY')
            cr.execute('SET LOCAL statement_timeout = 15000')
            try:
                cr.execute(sql, params)
                rows = cr.fetchall()
            except psycopg2.Error as e:
                raise UserError(_('The SQL query failed: %s', (e.pgerror or str(e)).strip().splitlines()[0]))
            finally:
                cr.rollback()
        return rows

    def _dsp_sql(self, opts):
        q = self._dsp_check_sql(self.sql_query)
        rng = date_range(opts.get('preset'), fields.Date.context_today(self), opts.get('start'), opts.get('end'))
        params = {'date_from': rng[0] if rng else None, 'date_to': rng[1] if rng else None,
                  'uid': self.env.uid, 'company_id': self.env.company.id}
        rows = self._dsp_sql_rows(q, params)
        num = lambda v: float(v) if isinstance(v, (int, float)) or (v is not None and str(v).replace('.', '', 1).lstrip('-').isdigit()) else 0
        if self.chart_type in ('kpi', 'gauge'):
            first = rows[0] if rows else ()
            return {'labels': [], 'values': [], 'total': next((num(v) for v in first if num(v) or v == 0), 0)}
        pairs = [(str(r[0]) if r and r[0] is not None else _('None'), num(r[1]) if len(r) > 1 else 0) for r in rows]
        if self.limit:
            pairs = pairs[:self.limit]
        return {'labels': [a for a, _b in pairs], 'values': [b for _a, b in pairs], 'total': sum(b for _a, b in pairs)}

    def _dsp_aggregate(self):
        if self.aggregation == 'count':
            return '__count'
        return '%s:%s' % (self.measure_field_id.name, self.aggregation)

    def _dsp_label(self, value):
        field = self.groupby_field_id
        if field.ttype == 'boolean':
            return _('Yes') if value else _('No')
        if not value and value != 0:
            return _('None')
        if field.ttype == 'many2one':
            return value.display_name or _('None')
        if field.ttype == 'selection':
            return dict(self.env[self.model_name]._fields[field.name]._description_selection(self.env)).get(value, value)
        if field.ttype in ('date', 'datetime'):
            d = value
            return {'day': d.strftime('%d %b %Y'), 'week': 'W%s %s' % (d.strftime('%V'), d.strftime('%G')),
                    'month': '%s %s' % (calendar.month_abbr[d.month], d.year), 'quarter': 'Q%s %s' % ((d.month - 1) // 3 + 1, d.year),
                    'year': str(d.year)}[self.date_interval]
        return str(value)

    def _dsp_bounds(self, field, a, b):
        if field.ttype == 'datetime':
            return [(field.name, '>=', datetime.combine(a, time.min)), (field.name, '<=', datetime.combine(b, time.max))]
        return [(field.name, '>=', a), (field.name, '<=', b)]

    def _dsp_extra_domain(self, opts):
        """Dashboard filters: field filters that exist on this model."""
        dom = []
        Model = self.env[self.model_name]
        values = opts.get('filters') or {}
        for flt in self.dashboard_id.filter_ids:
            ids = values.get(str(flt.id)) or values.get(flt.id)
            if ids and flt.field_name in Model._fields:
                dom.append((flt.field_name, 'in', [int(i) for i in (ids if isinstance(ids, list) else [ids])]))
        return dom

    def _dsp_query(self, opts):
        if self.source == 'sql':
            raise UserError(_('SQL items cannot open records.'))
        """(domain with dashboard filters and period, domain without the period, period range or None)"""
        base = self._dsp_domain() + self._dsp_extra_domain(opts)
        rng = date_range(opts.get('preset'), fields.Date.context_today(self), opts.get('start'), opts.get('end')) if self.date_field_id else None
        return (base + self._dsp_bounds(self.date_field_id, *rng) if rng else list(base)), base, rng

    @staticmethod
    def _dsp_key(value):
        if isinstance(value, models.BaseModel):
            return value.id or False
        if isinstance(value, (date, datetime)):
            return value.isoformat()
        return value

    def _dsp_compute(self, opts=None):
        self.ensure_one()
        opts = opts or {}
        Model = self.env[self.model_name]
        agg = self._dsp_aggregate()
        domain, base_domain, rng = self._dsp_query(opts)
        total = self._dsp_total(Model, domain)
        if self.chart_type in ('kpi', 'gauge') or not self.groupby_field_id:
            res = {'labels': [], 'values': [], 'total': total}
            if self.chart_type == 'kpi' and rng and opts.get('compare'):
                span = rng[1] - rng[0]
                p_end = rng[0] - relativedelta(days=1)
                prev = self._dsp_total(Model, base_domain + self._dsp_bounds(self.date_field_id, p_end - span, p_end))
                res.update({'prev': prev, 'trend': round((total - prev) / prev * 100, 1) if prev else (100.0 if total else 0.0),
                            'trend_label': _('vs previous period')})
            elif self.chart_type == 'kpi' and self.trend_field_id:
                res.update(self._dsp_trend(Model, domain, agg))
            return res
        gb = self.groupby_field_id.name
        is_date = self.groupby_field_id.ttype in ('date', 'datetime')
        if is_date:
            gb = '%s:%s' % (gb, self.date_interval)
        rows = self._dsp_rg(Model, domain, [gb], self._dsp_aggregates(), order=gb + ' asc' if is_date else None)
        rows = [(r[0], self._dsp_apply(r[1:])) for r in rows]
        if not is_date:
            rows.sort(key=lambda r: r[1], reverse=True)
        if self.limit:
            rows = rows[-self.limit:] if is_date else rows[:self.limit]
        return {'labels': [self._dsp_label(k) for k, _v in rows], 'values': [v for _k, v in rows], 'total': total,
                'keys': [self._dsp_key(k) for k, _v in rows]}

    def dsp_drill(self, options=None, key=None, has_key=False):
        """Open the records behind a KPI, a bar/slice/point or a table row."""
        self.ensure_one()
        domain, _base, _rng = self._dsp_query(dict(options or {}))
        label = self.name
        if has_key and self.groupby_field_id:
            f = self.groupby_field_id
            if f.ttype in ('date', 'datetime') and key:
                start = fields.Date.to_date(str(key)[:10])
                step = {'day': relativedelta(days=1), 'week': relativedelta(weeks=1), 'month': relativedelta(months=1),
                        'quarter': relativedelta(months=3), 'year': relativedelta(years=1)}[self.date_interval]
                domain = domain + self._dsp_bounds(f, start, start + step - relativedelta(days=1))
            else:
                domain = domain + [(f.name, '=', key if key not in (None, '') else False)]
        return {'type': 'ir.actions.act_window', 'name': label, 'res_model': self.model_name, 'domain': domain,
                'views': [(False, 'list'), (False, 'form')], 'target': 'current', 'context': {'create': False}}

    def _dsp_period(self, today):
        start = {'week': today - relativedelta(days=today.weekday()), 'month': today.replace(day=1),
                 'quarter': date(today.year, (today.month - 1) // 3 * 3 + 1, 1), 'year': date(today.year, 1, 1)}[self.trend_period]
        step = {'week': relativedelta(weeks=1), 'month': relativedelta(months=1), 'quarter': relativedelta(months=3),
                'year': relativedelta(years=1)}[self.trend_period]
        return start, step

    def _dsp_trend(self, Model, domain, agg):
        """Current period so far vs the same span of the previous period."""
        today = fields.Date.context_today(self)
        start, step = self._dsp_period(today)
        f = self.trend_field_id

        def bounds(a, b):
            if f.ttype == 'datetime':
                return [(f.name, '>=', datetime.combine(a, time.min)), (f.name, '<=', datetime.combine(b, time.max))]
            return [(f.name, '>=', a), (f.name, '<=', b)]
        cur = self._dsp_total(Model, domain + bounds(start, today))
        p_start = start - step
        p_end = min(p_start + (today - start), start - relativedelta(days=1))
        prev = self._dsp_total(Model, domain + bounds(p_start, p_end))
        pct = round((cur - prev) / prev * 100, 1) if prev else (100.0 if cur else 0.0)
        return {'total': cur, 'prev': prev, 'trend': pct, 'trend_label': dict(self._fields['trend_period'].selection)[self.trend_period]}

    def _dsp_data(self, opts=None):
        self.ensure_one()
        res = {'id': self.id, 'name': self.name, 'type': self.chart_type, 'color': self.color or '#1d4ed8', 'source': self.source,
               'width': int(self.width), 'height': self.height, 'model': self.model_name, 'target': self.target,
               'prefix': self.prefix or '', 'suffix': self.suffix or '', 'trend': None,
               'measure': (_('Value') if self.source == 'sql' or self.formula else
                           self.measure_field_id.field_description if self.aggregation != 'count' else _('Records')),
               'aggregation': self.aggregation, 'error': False, 'labels': [], 'values': [], 'total': 0}
        try:
            res.update(self._dsp_sql(opts or {}) if self.source == 'sql' else self._dsp_compute(opts))
        except (AccessError, UserError, ValueError, KeyError) as e:
            res['error'] = str(e.args[0] if getattr(e, 'args', None) else e)
        return res

    def dsp_refresh(self):
        return [item._dsp_data() for item in self]


class DspFilter(models.Model):
    _name = 'dsp.filter'
    _description = 'Dashboard Filter'
    _order = 'sequence, id'

    dashboard_id = fields.Many2one('dsp.dashboard', required=True, ondelete='cascade', index=True)
    sequence = fields.Integer(default=10)
    name = fields.Char('Label', required=True, translate=True)
    relation_model_id = fields.Many2one('ir.model', 'Choose from', required=True, ondelete='cascade',
                                        domain=[('transient', '=', False), ('abstract', '=', False)],
                                        help='e.g. Users to filter by salesperson, Contacts to filter by customer.')
    field_name = fields.Char('Field name', required=True,
                             help='Technical name of the field on the dashboard items, e.g. user_id, partner_id, company_id. '
                                  'Items without this field ignore the filter.')
    domain = fields.Char('Choices filter', default='[]')

    def _dsp_filter_info(self):
        self.ensure_one()
        Model = self.env[self.relation_model_id.model]
        try:
            dom = safe_eval(self.domain or '[]', {'uid': self.env.uid})
            recs = Model.search(list(dom), limit=200)
            choices = [[r.id, r.display_name] for r in recs]
        except Exception:
            choices = []
        return {'id': self.id, 'name': self.name, 'choices': choices}
