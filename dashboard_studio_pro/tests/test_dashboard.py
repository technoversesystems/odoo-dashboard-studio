import json

from odoo.exceptions import UserError
from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestDashboard(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.partner_model = cls.env['ir.model']._get('res.partner')
        F = cls.env['ir.model.fields']
        cls.f_country = F._get('res.partner', 'country_id')
        cls.f_create = F._get('res.partner', 'create_date')
        cls.f_color = F._get('res.partner', 'color')
        be = cls.env.ref('base.be')
        cls.env['res.partner'].create([{'name': 'DSP %s' % i, 'country_id': be.id, 'color': i} for i in range(3)])
        cls.dash = cls.env['dsp.dashboard'].create({'name': 'Test dashboard', 'item_ids': [
            (0, 0, {'name': 'Contacts', 'chart_type': 'kpi', 'model_id': cls.partner_model.id, 'sequence': 1}),
            (0, 0, {'name': 'By country', 'chart_type': 'bar', 'model_id': cls.partner_model.id, 'groupby_field_id': cls.f_country.id, 'limit': 3, 'sequence': 2}),
            (0, 0, {'name': 'New per month', 'chart_type': 'line', 'model_id': cls.partner_model.id, 'groupby_field_id': cls.f_create.id,
                    'date_interval': 'month', 'sequence': 3}),
            (0, 0, {'name': 'Colour sum', 'chart_type': 'pie', 'model_id': cls.partner_model.id, 'aggregation': 'sum',
                    'measure_field_id': cls.f_color.id, 'groupby_field_id': cls.f_country.id, 'domain': "[('name', 'like', 'DSP ')]", 'sequence': 4}),
        ]})

    def test_data(self):
        data = self.dash.dsp_data()
        kpi, bar, line, pie = data['items']
        self.assertEqual(kpi['total'], self.env['res.partner'].search_count([]))
        self.assertFalse(kpi['error'])
        self.assertLessEqual(len(bar['labels']), 3)
        self.assertEqual(bar['values'], sorted(bar['values'], reverse=True))
        self.assertIn('Belgium', bar['labels'])
        self.assertTrue(line['labels'])
        self.assertEqual(sum(line['values']), kpi['total'])
        self.assertEqual(pie['labels'], ['Belgium'])
        self.assertEqual(pie['values'], [3])
        self.assertNotIn(False, bar['labels'])

    def test_labels(self):
        item = self.dash.item_ids[1]
        self.assertEqual(item._dsp_label(self.env['res.country']), 'None')
        item.groupby_field_id = self.env['ir.model.fields']._get('res.partner', 'is_company')
        self.assertEqual([item._dsp_label(True), item._dsp_label(False)], ['Yes', 'No'])

    def test_bad_filter_and_measure(self):
        item = self.dash.item_ids[0]
        item.domain = "[('nope'"
        self.assertTrue(item._dsp_data()['error'])
        with self.assertRaises(ValidationError):
            item.write({'aggregation': 'sum', 'measure_field_id': False})

    def test_access_respected(self):
        user = self.env['res.users'].create({'name': 'Viewer', 'login': 'dsp_viewer', 'groups_id': [(6, 0, [self.env.ref('base.group_user').id])]})
        data = self.dash.with_user(user).dsp_data()
        self.assertEqual(len(data['items']), 4)
        self.assertTrue(self.env['dsp.dashboard'].with_user(user).dsp_list())

    def test_gauge_trend_theme(self):
        P = self.env['res.partner']
        item = self.dash.item_ids[0]
        item.write({'chart_type': 'gauge', 'target': 1000.0})
        d = item._dsp_data()
        self.assertEqual(d['target'], 1000.0)
        self.assertEqual(d['total'], P.search_count([]))
        item.write({'chart_type': 'kpi', 'trend_field_id': self.f_create.id, 'trend_period': 'year'})
        d = item._dsp_data()
        self.assertIsNotNone(d['trend'])
        self.assertGreaterEqual(d['total'], 3)
        self.assertEqual(self.dash.dsp_data()['theme'], 'ocean')
        for t in ('hbar', 'area', 'donut', 'table'):
            self.dash.item_ids[1].chart_type = t
            self.assertIn('Belgium', self.dash.item_ids[1]._dsp_data()['labels'])

    def test_period_and_field_filters(self):
        P = self.env['res.partner']
        kpi = self.dash.item_ids[0]
        kpi.date_field_id = self.f_create
        all_n = P.search_count([])
        d = self.dash.dsp_data({'preset': 'all'})['items'][0]
        self.assertEqual(d['total'], all_n)
        d = self.dash.dsp_data({'preset': 'today', 'compare': True})['items'][0]
        self.assertGreaterEqual(d['total'], 3)
        self.assertIsNotNone(d['trend'])
        d = self.dash.dsp_data({'preset': 'last_year'})['items'][0]
        self.assertLess(d['total'], all_n)
        d = self.dash.dsp_data({'preset': 'custom', 'start': '2000-01-01', 'end': '2000-01-02'})['items'][0]
        self.assertEqual(d['total'], 0)
        be = self.env.ref('base.be')
        flt = self.env['dsp.filter'].create({'dashboard_id': self.dash.id, 'name': 'Country', 'field_name': 'country_id',
                                             'relation_model_id': self.env['ir.model']._get('res.country').id})
        data = self.dash.dsp_data({'filters': {str(flt.id): [be.id]}})
        self.assertEqual(data['items'][0]['total'], P.search_count([('country_id', '=', be.id)]))
        self.assertTrue(data['filters'][0]['choices'])
        self.assertEqual(data['presets'][0][0], 'all')

    def test_save_layout(self):
        items = self.dash.item_ids.sorted('sequence')
        order = [items[2], items[0], items[3], items[1]]
        self.dash.dsp_save_layout([{'id': order[0].id, 'width': 12, 'height': 'l'}, {'id': order[1].id, 'width': 99},
                                   {'id': order[2].id}, {'id': order[3].id, 'height': 's'}, {'id': 999999}])
        self.assertEqual(self.dash.item_ids.sorted('sequence').ids, [i.id for i in order])
        self.assertEqual((order[0].width, order[0].height), ('12', 'l'))
        self.assertNotEqual(order[1].width, '99')
        self.assertEqual(order[3].height, 's')
        self.assertTrue(self.dash.dsp_data()['designer'])
        viewer = self.env['res.users'].create({'name': 'V2', 'login': 'dsp_v2', 'groups_id': [(6, 0, [self.env.ref('base.group_user').id])]})
        self.assertFalse(self.dash.with_user(viewer).dsp_data()['designer'])
        with self.assertRaises(Exception):
            self.dash.with_user(viewer).dsp_save_layout([{'id': order[0].id, 'width': 3}])

    def test_drill(self):
        P = self.env['res.partner']
        be = self.env.ref('base.be')
        kpi, bar, line, pie = self.dash.item_ids.sorted('sequence')
        act = kpi.dsp_drill()
        self.assertEqual(act['res_model'], 'res.partner')
        self.assertEqual(P.search_count(act['domain']), P.search_count([]))
        data = bar._dsp_data()
        i = data['labels'].index('Belgium')
        self.assertEqual(data['keys'][i], be.id)
        act = bar.dsp_drill(key=data['keys'][i], has_key=True)
        self.assertEqual(P.search_count(act['domain']), data['values'][i])
        data = line._dsp_data()
        act = line.dsp_drill(key=data['keys'][-1], has_key=True)
        self.assertEqual(P.search_count(act['domain']), data['values'][-1])
        act = pie.dsp_drill(options={'preset': 'all'}, key=be.id, has_key=True)
        self.assertEqual(P.search_count(act['domain']), 3)

    def test_formula_and_sql(self):
        kpi, bar, line, pie = self.dash.item_ids.sorted('sequence')
        pie.write({'formula': 'a / b', 'aggregation2': 'count'})
        d = pie._dsp_data()
        self.assertEqual(d['values'], [1.0])  # colours 0+1+2 = 3 over 3 partners
        pie.formula = 'a / (b - b)'
        self.assertEqual(pie._dsp_data()['values'], [0])
        with self.assertRaises(ValidationError):
            pie.formula = '__import__("os")'
        M = self.env['dsp.item']
        sql = M.create({'name': 'SQL', 'dashboard_id': self.dash.id, 'source': 'sql', 'chart_type': 'bar',
                        'sql_query': "SELECT code, 1 FROM res_country WHERE code IN ('BE', 'FR') ORDER BY code"})
        d = sql._dsp_data()
        self.assertFalse(d['error'])
        self.assertEqual(d['labels'], ['BE', 'FR'])
        sql.write({'chart_type': 'kpi', 'sql_query': 'SELECT count(*) FROM res_country'})
        self.assertGreater(sql._dsp_data()['total'], 100)
        for bad in ('DELETE FROM res_partner', 'SELECT 1; DROP TABLE res_partner', 'WITH x AS (DELETE FROM res_partner RETURNING id) SELECT 1'):
            with self.assertRaises(ValidationError):
                sql.sql_query = bad
        self.assertEqual(M.search_count([('id', '=', sql.id)]), 1)
        designer = self.env['res.users'].create({'name': 'Designer', 'login': 'dsp_designer', 'groups_id': [
            (6, 0, [self.env.ref('base.group_user').id, self.env.ref('dashboard_studio_pro.group_dsp_manager').id])]})
        with self.assertRaises(Exception):
            M.with_user(designer).create({'name': 'Sneaky', 'dashboard_id': self.dash.id, 'source': 'sql', 'chart_type': 'kpi',
                                          'sql_query': 'SELECT 1'})

    def test_templates(self):
        W = self.env['dsp.template.wizard']
        keys = [k for k, _n in W._template_selection()]
        self.assertIn('contacts', keys)
        for key in ('sales', 'crm', 'inventory', 'accounting', 'hr'):
            from odoo.addons.dashboard_studio_pro.models.templates import TEMPLATES
            self.assertEqual(key in keys, TEMPLATES[key]['model'] in self.env)
        dash = W._build('contacts')
        self.assertEqual(len(dash.item_ids), 6)
        data = dash.dsp_data({'preset': 'all'})
        self.assertFalse([i['error'] for i in data['items'] if i['error']])
        act = W.create({'template': 'contacts'}).action_create()
        self.assertEqual(act['tag'], 'dsp_dashboard')
        for key in keys:
            d = W._build(key)
            self.assertTrue(d.item_ids, key)
            self.assertFalse([i['error'] for i in d.dsp_data({'preset': 'all'})['items'] if i['error']], key)

    def test_visibility_xlsx_digest(self):
        Users = self.env['res.users']
        u1 = Users.create({'name': 'U1', 'login': 'dsp_u1', 'email': 'u1@example.com', 'groups_id': [(6, 0, [self.env.ref('base.group_user').id])]})
        u2 = Users.create({'name': 'U2', 'login': 'dsp_u2', 'email': 'u2@example.com', 'groups_id': [(6, 0, [self.env.ref('base.group_user').id])]})
        D = self.env['dsp.dashboard']
        self.assertIn(self.dash, D.with_user(u1).search([]))
        self.dash.user_ids = u1
        self.assertIn(self.dash, D.with_user(u1).search([]))
        self.assertNotIn(self.dash, D.with_user(u2).search([]))
        self.assertFalse(self.env['dsp.item'].with_user(u2).search([('dashboard_id', '=', self.dash.id)]))
        xlsx = self.dash.dsp_xlsx()
        self.assertEqual(xlsx[:2], b'PK')
        self.dash.write({'digest_interval': 'daily', 'digest_user_ids': [(6, 0, u1.ids)]})
        before = self.env['mail.mail'].search_count([])
        self.env['dsp.dashboard']._cron_digest()
        mails = self.env['mail.mail'].search([], order='id desc', limit=1)
        self.assertEqual(self.env['mail.mail'].search_count([]), before + 1)
        self.assertIn('Contacts', mails.body_html)
        self.env['dsp.dashboard']._cron_digest()  # already sent today
        self.assertEqual(self.env['mail.mail'].search_count([]), before + 1)
        self.dash.action_create_share_link()
        self.assertIn('/dashboard/share/%s/' % self.dash.id, self.dash.share_url)
        self.dash.action_revoke_share_link()
        self.assertFalse(self.dash.share_url)


from odoo.tests import HttpCase


@tagged('post_install', '-at_install')
class TestDashboardShare(HttpCase):

    def test_share_page(self):
        M = self.env['ir.model']._get('res.country')
        dash = self.env['dsp.dashboard'].create({'name': 'Public board', 'item_ids': [
            (0, 0, {'name': 'Countries KPI', 'chart_type': 'kpi', 'model_id': M.id}),
            (0, 0, {'name': 'By currency', 'chart_type': 'bar', 'model_id': M.id,
                    'groupby_field_id': self.env['ir.model.fields']._get('res.country', 'currency_id').id})]})
        dash.action_create_share_link()
        r = self.url_open('/dashboard/share/%s/%s' % (dash.id, dash.sudo().share_token))
        self.assertEqual(r.status_code, 200)
        self.assertIn('Countries KPI', r.text)
        self.assertEqual(self.url_open('/dashboard/share/%s/wrong' % dash.id).status_code, 404)
        self.authenticate('admin', 'admin')
        r = self.url_open('/dashboard/xlsx/%s' % dash.id)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.content[:2], b'PK')


class TestDashboardAI(TransactionCase):

    def test_ai_item_and_insights(self):
        from unittest.mock import patch
        D = self.env['dsp.dashboard']
        dash = D.create({'name': 'AI board'})
        with self.assertRaises(UserError):
            dash.dsp_ai_item('contacts by country')  # no key configured
        spec = {'name': 'Contacts by country', 'chart_type': 'hbar', 'model': 'res.partner', 'aggregation': 'count',
                'groupby': 'country_id', 'domain': [['is_company', '=', False]], 'date_field': 'create_date'}
        with patch.object(type(D), '_dsp_ai', return_value=json.dumps(spec)):
            data = dash.dsp_ai_item('contacts by country')
        self.assertFalse(data['error'])
        item = dash.item_ids
        self.assertEqual((item.chart_type, item.model_name, item.groupby_field_id.name), ('hbar', 'res.partner', 'country_id'))
        self.assertIn('is_company', item.domain)
        for bad in ({'model': 'ir.config_parameter', 'chart_type': 'kpi'}, {'model': 'res.partner', 'chart_type': 'bar', 'groupby': 'nope'},
                    {'model': 'res.partner', 'chart_type': 'kpi', 'domain': [['nope', '=', 1]]}):
            with patch.object(type(D), '_dsp_ai', return_value=json.dumps(bad)):
                with self.assertRaises(UserError):
                    dash.dsp_ai_item('x')
        self.assertEqual(len(dash.item_ids), 1)
        with patch.object(type(D), '_dsp_ai', return_value='{"insights": ["Most contacts have no country."]}'):
            self.assertEqual(dash.dsp_ai_insights(), ['Most contacts have no country.'])
        self.assertIn('res.partner', dash._dsp_catalog())


@tagged('post_install', '-at_install')
class TestDashboardApp(HttpCase):

    def test_app_page(self):
        dash = self.env['dsp.dashboard'].create({'name': 'App board', 'item_ids': [
            (0, 0, {'name': 'Country KPI', 'chart_type': 'kpi', 'model_id': self.env['ir.model']._get('res.country').id})]})
        self.authenticate('admin', 'admin')
        r = self.url_open('/dashboard/app?dashboard_id=%s&preset=year' % dash.id)
        self.assertEqual(r.status_code, 200)
        self.assertIn('Country KPI', r.text)
        self.assertIn('App board', r.text)
