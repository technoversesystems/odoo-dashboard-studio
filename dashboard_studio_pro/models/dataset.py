import base64
import csv
import io
import ipaddress
import json
import socket
from urllib.parse import urlparse

import requests

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools.safe_eval import safe_eval

MAX_ROWS = 50000
ADMIN_TYPES = ('url', 'postgres', 'mysql')


class DspDataset(models.Model):
    _name = 'dsp.dataset'
    _description = 'Dashboard data source'
    _order = 'name'

    name = fields.Char(required=True)
    kind = fields.Selection([('file', 'CSV / Excel file'), ('url', 'JSON API (URL)'), ('postgres', 'External PostgreSQL'),
                             ('mysql', 'External MySQL')], default='file', required=True)
    file = fields.Binary(attachment=True)
    file_name = fields.Char()
    url = fields.Char('URL', help='Must return JSON: a list of objects, or an object holding that list.')
    json_path = fields.Char('List key', help='e.g. data or result.items when the list is inside an object.')
    headers = fields.Text('HTTP headers (JSON)', groups='base.group_system')
    db_host = fields.Char('Host')
    db_port = fields.Integer('Port')
    db_name = fields.Char('Database')
    db_user = fields.Char('User')
    db_password = fields.Char('Password', groups='base.group_system')
    query = fields.Text('SELECT query')
    python_code = fields.Text('Python transform', help='Optional. Runs on the loaded rows (list of dicts) as "rows"; '
                                                       'assign the result to "rows", e.g.\nrows = [r for r in rows if r["amount"]]\n'
                                                       'for r in rows: r["margin"] = r["price"] - r["cost"]')
    auto_refresh = fields.Boolean('Refresh every hour', help='URL and database sources only.')
    rows_json = fields.Text(readonly=True)
    columns = fields.Char(readonly=True)
    row_count = fields.Integer(readonly=True)
    last_refresh = fields.Datetime(readonly=True)
    error = fields.Char(readonly=True)

    # ---------------------------------------------------------------- rights
    def _check_admin(self, vals_list):
        if self.env.su or self.env.user.has_group('base.group_system'):
            return
        risky = ('url', 'headers', 'db_host', 'db_port', 'db_name', 'db_user', 'db_password', 'query', 'python_code')
        if any(v.get('kind') in ADMIN_TYPES or any(k in v for k in risky) for v in vals_list):
            raise AccessError(_('Only Settings administrators can set up URL, database or Python data sources.'))

    @api.model_create_multi
    def create(self, vals_list):
        self._check_admin(vals_list)
        return super().create(vals_list)

    def write(self, vals):
        self._check_admin([vals])
        return super().write(vals)

    # ---------------------------------------------------------------- loading
    def _load_file(self):
        if not self.file:
            raise UserError(_('Upload a CSV or Excel file.'))
        f = self.file
        raw = base64.b64decode(f) if isinstance(f, (bytes, str)) else bytes(f)  # Odoo 20: BinaryValue holds raw bytes
        name = (self.file_name or '').lower()
        if name.endswith(('.xlsx', '.xlsm')):
            import openpyxl
            ws = openpyxl.load_workbook(io.BytesIO(raw), read_only=True, data_only=True).active
            it = ws.iter_rows(values_only=True)
            head = [str(h or 'col%s' % i) for i, h in enumerate(next(it, []), 1)]
            return [dict(zip(head, r)) for r, _i in zip(it, range(MAX_ROWS))]
        if name.endswith('.xls'):
            import xlrd
            sh = xlrd.open_workbook(file_contents=raw).sheet_by_index(0)
            head = [str(h) for h in sh.row_values(0)]
            return [dict(zip(head, sh.row_values(i))) for i in range(1, min(sh.nrows, MAX_ROWS + 1))]
        text = raw.decode('utf-8-sig', errors='replace')
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=',;\t|') if text.strip() else csv.excel
        return [r for r, _i in zip(csv.DictReader(io.StringIO(text), dialect=dialect), range(MAX_ROWS))]

    @staticmethod
    def _public_url(url):
        p = urlparse(url or '')
        if p.scheme not in ('http', 'https') or not p.hostname:
            raise UserError(_('The URL must start with http:// or https://.'))
        for info in socket.getaddrinfo(p.hostname, None):
            ip = ipaddress.ip_address(info[4][0])
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
                raise UserError(_('Internal network addresses are not allowed.'))

    def _load_url(self):
        self._public_url(self.url)
        hdr = json.loads(self.sudo().headers or '{}')
        r = requests.get(self.url, headers=hdr, timeout=30, allow_redirects=False)
        r.raise_for_status()
        data = r.json()
        for key in (self.json_path or '').split('.'):
            if key and isinstance(data, dict):
                data = data.get(key)
        if isinstance(data, dict):
            data = [data]
        if not isinstance(data, list):
            raise UserError(_('The URL did not return a list of records.'))
        return [d if isinstance(d, dict) else {'value': d} for d in data[:MAX_ROWS]]

    def _load_db(self):
        q = (self.query or '').strip().rstrip(';')
        self.env['dsp.item']._dsp_check_sql(q)
        me = self.sudo()
        if self.kind == 'postgres':
            import psycopg2
            conn = psycopg2.connect(host=self.db_host, port=self.db_port or 5432, dbname=self.db_name, user=self.db_user,
                                    password=me.db_password, connect_timeout=10, options='-c statement_timeout=30000')
            conn.set_session(readonly=True)
        else:
            try:
                import pymysql
            except ImportError:
                raise UserError(_('Install the Python package "pymysql" on the server to use MySQL sources.'))
            conn = pymysql.connect(host=self.db_host, port=self.db_port or 3306, database=self.db_name, user=self.db_user,
                                   password=me.db_password, connect_timeout=10, read_timeout=30)
        try:
            cur = conn.cursor()
            cur.execute(q)
            head = [d[0] for d in cur.description]
            return [dict(zip(head, r)) for r in cur.fetchmany(MAX_ROWS)]
        finally:
            conn.close()

    def action_refresh(self):
        for ds in self:
            try:
                rows = {'file': ds._load_file, 'url': ds._load_url}.get(ds.kind, ds._load_db)()
                if ds.python_code:
                    ctx = {'rows': rows, 'len': len, 'sum': sum, 'min': min, 'max': max, 'round': round, 'sorted': sorted}
                    try:
                        safe_eval(ds.python_code, ctx, mode='exec', nocopy=True)  # Odoo <= 18
                    except TypeError:
                        safe_eval(ds.python_code, ctx, mode='exec')  # Odoo 19+ updates ctx itself
                    rows = ctx['rows']
                rows = json.loads(json.dumps(list(rows)[:MAX_ROWS], default=str))
                cols = list(rows[0].keys()) if rows else []
                super(DspDataset, ds).write({'rows_json': json.dumps(rows), 'columns': ', '.join(cols), 'row_count': len(rows),
                                             'last_refresh': fields.Datetime.now(), 'error': False})
            except Exception as e:  # noqa: BLE001 - show any loading problem on the record
                super(DspDataset, ds).write({'error': str(e)[:500], 'last_refresh': fields.Datetime.now()})
        return True

    def _dsp_rows(self):
        self.ensure_one()
        if not self.rows_json:
            if self.error:
                raise UserError(self.error)
            raise UserError(_('Data source "%s" has no data yet: click Refresh data.', self.name))
        return json.loads(self.rows_json)

    @api.model
    def _cron_refresh(self):
        self.search([('auto_refresh', '=', True), ('kind', '!=', 'file')]).action_refresh()
