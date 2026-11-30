import base64
import json
from unittest.mock import patch

from odoo.exceptions import AccessError, ValidationError
from odoo.tests import TransactionCase, tagged


def _file(raw):
    try:
        from odoo.tools.binary import BinaryBytes  # Odoo 20
        return BinaryBytes(raw)
    except ImportError:
        return base64.b64encode(raw)


@tagged('post_install', '-at_install')
class TestAdvanced(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.pm = cls.env['ir.model']._get('res.partner')
        F = cls.env['ir.model.fields']
        cls.f_country = F._get('res.partner', 'country_id')
        cls.f_company = F._get('res.partner', 'is_company')
        cls.f_color = F._get('res.partner', 'color')
        be, fr = cls.env.ref('base.be'), cls.env.ref('base.fr')
        cls.env['res.partner'].create([{'name': 'ADV %s' % i, 'country_id': (be if i % 2 else fr).id, 'color': i,
                                        'is_company': i < 2} for i in range(5)])
        cls.dom = "[('name', 'like', 'ADV ')]"
        cls.dash = cls.env['dsp.dashboard'].create({'name': 'Adv'})

    def item(self, **kw):
        vals = {'name': kw.get('chart_type', 'x'), 'dashboard_id': self.dash.id, 'model_id': self.pm.id, 'domain': self.dom}
        vals.update(kw)
        return self.env['dsp.item'].create(vals)

    def test_stacked_heatmap(self):
        for t in ('stacked', 'heatmap'):
            d = self.item(chart_type=t, groupby_field_id=self.f_country.id, groupby2_field_id=self.f_company.id)._dsp_data()
            self.assertFalse(d['error'])
            self.assertEqual(set(d['labels']), {'Belgium', 'France'})
            self.assertEqual(sum(sum(s['values']) for s in d['series']), 5)
        with self.assertRaises(ValidationError):
            self.item(chart_type='iframe', iframe_url='javascript:alert(1)')

    def test_two_measures_sort_records(self):
        d = self.item(chart_type='multiline', groupby_field_id=self.f_country.id, aggregation='sum', measure_field_id=self.f_color.id,
                      aggregation2='count')._dsp_data()
        self.assertEqual(sorted(d['values']), [4, 6])
        self.assertEqual(sorted(d['series'][0]['values']), [2, 3])
        d = self.item(chart_type='bar', groupby_field_id=self.f_country.id, sort_by='label')._dsp_data()
        self.assertEqual(d['labels'], ['Belgium', 'France'])
        d = self.item(chart_type='records', aggregation='sum', measure_field_id=self.f_color.id, limit=2)._dsp_data()
        self.assertEqual([r[2] for r in d['rows']], [4, 3])
        d = self.item(chart_type='bullet', target=10)._dsp_data()
        self.assertEqual(d['total'], 5)
        d = self.item(chart_type='kpi', use_currency=True)._dsp_data()
        self.assertTrue(d['prefix'] or d['suffix'])

    def test_kpi(self):
        K = self.env['dsp.kpi']
        parent = K.create({'name': 'All', 'mode': 'children', 'target': 10})
        K.create({'name': 'Companies', 'parent_id': parent.id, 'model_id': self.pm.id, 'domain': self.dom + " + [('color', '<', 2)]"})
        K.create({'name': 'Manual', 'parent_id': parent.id, 'mode': 'manual', 'value': 3})
        parent.action_compute()
        self.assertEqual(parent.value, 5)
        self.assertEqual(parent.achievement, 50)
        self.assertEqual(len(parent.value_ids), 1)
        parent.action_compute()
        self.assertEqual(len(parent.value_ids), 1)
        d = self.item(chart_type='kpi_target', kpi_id=parent.id, model_id=False)._dsp_data()
        self.assertFalse(d['error'])
        self.assertEqual(d['kpi']['pct'], 50)
        self.assertEqual(len(d['kpi']['children']), 2)

    def test_dataset(self):
        csv = 'region;amount;kind\nNorth;10;a\nSouth;5;b\nNorth;7;b\n'
        ds = self.env['dsp.dataset'].create({'name': 'CSV', 'kind': 'file', 'file': _file(csv.encode()), 'file_name': 's.csv',
                                             'python_code': 'for r in rows:\n    r["double"] = float(r["amount"]) * 2'})
        ds.action_refresh()
        self.assertFalse(ds.error)
        self.assertEqual(ds.row_count, 3)
        self.assertIn('double', ds.columns)
        d = self.item(source='dataset', model_id=False, dataset_id=ds.id, ds_label='region', ds_value='double',
                      aggregation='sum', chart_type='bar')._dsp_data()
        self.assertFalse(d['error'])
        self.assertEqual(d['labels'], ['North', 'South'])
        self.assertEqual(d['values'], [34, 10])
        d = self.item(source='dataset', model_id=False, dataset_id=ds.id, ds_label='region', ds_series='kind', chart_type='stacked')._dsp_data()
        self.assertEqual(len(d['series']), 2)
        # only admins may set up URL / database / Python sources
        U = self.env['res.users']
        gkey = 'group_ids' if 'group_ids' in U._fields else 'groups_id'
        mgr = U.with_context(no_reset_password=True).create({'name': 'DSP mgr', 'login': 'dspmgr', gkey: [(6, 0, [
            self.env.ref('base.group_user').id, self.env.ref('dashboard_studio_pro.group_dsp_manager').id])]})
        with self.assertRaises(AccessError):
            self.env['dsp.dataset'].with_user(mgr).create({'name': 'x', 'kind': 'url', 'url': 'https://example.com'})
        bad = self.env['dsp.dataset'].create({'name': 'local', 'kind': 'url', 'url': 'http://127.0.0.1/x'})
        bad.action_refresh()
        self.assertTrue(bad.error)

    def test_ai_chat(self):
        D = self.env['dsp.dashboard']
        self.item(chart_type='bar', groupby_field_id=self.f_country.id)
        with patch.object(type(D), '_dsp_ai', return_value=json.dumps({'answer': 'Belgium leads.', 'chart': None})):
            res = self.dash.dsp_ai_chat([{'role': 'user', 'text': 'Which country leads?'}])
        self.assertEqual(res['answer'], 'Belgium leads.')
        self.assertFalse(res['item'])
