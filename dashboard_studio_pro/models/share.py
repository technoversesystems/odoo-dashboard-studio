"""Who sees a dashboard, secret share links, Excel export and the e-mail digest."""
import io
import secrets

from markupsafe import Markup, escape

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError


def fmt(v):
    try:
        v = float(v or 0)
    except (TypeError, ValueError):
        return str(v)
    return ('{:,.0f}' if abs(v) >= 100 or v == int(v) else '{:,.2f}').format(v)


class DspDashboard(models.Model):
    _inherit = 'dsp.dashboard'

    user_ids = fields.Many2many('res.users', 'dsp_dashboard_user_rel', 'dashboard_id', 'user_id', string='Visible to users',
                                help='Leave users and groups empty to show the dashboard to everyone with Dashboard Studio access.')
    group_ids = fields.Many2many('res.groups', 'dsp_dashboard_group_rel', 'dashboard_id', 'group_id', string='Visible to groups')
    share_token = fields.Char(copy=False, groups='dashboard_studio_pro.group_dsp_manager')
    share_user_id = fields.Many2one('res.users', 'Shared as', copy=False, readonly=True,
                                    help='The public link shows data with the access rights of this user.')
    share_url = fields.Char(compute='_compute_share_url')
    digest_interval = fields.Selection([('none', 'Off'), ('daily', 'Daily'), ('weekly', 'Weekly (Monday)'), ('monthly', 'Monthly (1st)')],
                                       'E-mail digest', default='none', required=True)
    digest_user_ids = fields.Many2many('res.users', 'dsp_dashboard_digest_rel', 'dashboard_id', 'user_id', string='Send to')
    digest_last = fields.Date('Last digest', readonly=True, copy=False)

    @api.depends('share_token')
    def _compute_share_url(self):
        base = self.get_base_url()
        for d in self:
            token = d.sudo().share_token
            d.share_url = '%s/dashboard/share/%s/%s' % (base, d.id, token) if token else False

    def action_create_share_link(self):
        for d in self:
            d.sudo().write({'share_token': secrets.token_urlsafe(24), 'share_user_id': self.env.uid})
        return True

    def action_revoke_share_link(self):
        self.sudo().write({'share_token': False, 'share_user_id': False})
        return True

    # ------------------------------------------------------------------ exports
    def dsp_xlsx(self, options=None):
        """Excel file (bytes): one sheet with every item, values per group."""
        self.ensure_one()
        import xlsxwriter
        data = self.dsp_data(options)
        buf = io.BytesIO()
        wb = xlsxwriter.Workbook(buf, {'in_memory': True})
        ws = wb.add_worksheet(self.name[:31])
        bold = wb.add_format({'bold': True})
        title = wb.add_format({'bold': True, 'font_size': 14})
        num = wb.add_format({'num_format': '#,##0.00'})
        ws.write(0, 0, self.name, title)
        row = 2
        for item in data['items']:
            ws.write(row, 0, item['name'], bold)
            if item['error']:
                ws.write(row, 1, item['error'])
            elif item['type'] in ('kpi', 'gauge'):
                ws.write_number(row, 1, float(item['total'] or 0), num)
                if item.get('target'):
                    ws.write(row, 2, _('Target'))
                    ws.write_number(row, 3, float(item['target']), num)
            else:
                ws.write(row, 1, item['measure'], bold)
                for label, value in zip(item['labels'], item['values']):
                    row += 1
                    ws.write(row, 0, str(label))
                    ws.write_number(row, 1, float(value or 0), num)
            row += 2
        ws.set_column(0, 0, 38)
        ws.set_column(1, 3, 16)
        wb.close()
        return buf.getvalue()

    def action_export_xlsx(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_url', 'url': '/dashboard/xlsx/%s' % self.id, 'target': 'self'}

    # ------------------------------------------------------------------ digest
    def _dsp_digest_html(self):
        self.ensure_one()
        data = self.dsp_data({'preset': self.date_preset})
        parts = [Markup('<h2 style="margin:0 0 4px;font-family:Arial">%s</h2>') % self.name]
        if self.description:
            parts.append(Markup('<p style="color:#6b7280;font-family:Arial">%s</p>') % self.description)
        kpis = [i for i in data['items'] if i['type'] in ('kpi', 'gauge') and not i['error']]
        if kpis:
            cells = Markup('').join(
                Markup('<td style="padding:12px 16px;border:1px solid #e5e7eb;border-radius:8px;font-family:Arial">'
                       '<div style="color:#6b7280;font-size:12px">%s</div><div style="font-size:24px;font-weight:bold;color:%s">%s%s%s</div>%s</td>')
                % (i['name'], i['color'], i['prefix'], fmt(i['total']), i['suffix'],
                   Markup('<div style="font-size:12px;color:%s">%s%s%% %s</div>') % (
                       '#16a34a' if i['trend'] >= 0 else '#dc2626', '+' if i['trend'] >= 0 else '', i['trend'], i.get('trend_label', ''))
                   if i.get('trend') is not None else '')
                for i in kpis)
            parts.append(Markup('<table style="border-collapse:separate;border-spacing:8px"><tr>%s</tr></table>') % cells)
        for i in data['items']:
            if i['type'] in ('kpi', 'gauge') or i['error'] or not i['labels']:
                continue
            rows = Markup('').join(Markup('<tr><td style="padding:4px 12px 4px 0">%s</td><td style="text-align:right">%s</td></tr>')
                                   % (l, fmt(v)) for l, v in list(zip(i['labels'], i['values']))[:10])
            parts.append(Markup('<h3 style="font-family:Arial;margin:18px 0 6px">%s</h3>'
                                '<table style="font-family:Arial;font-size:13px">%s</table>') % (i['name'], rows))
        parts.append(Markup('<p style="margin-top:20px"><a href="%s/odoo/action-dashboard_studio_pro.dsp_client_action">%s</a></p>')
                     % (self.get_base_url(), _('Open the dashboard in Odoo')))
        return Markup('').join(parts)

    def _dsp_digest_due(self, today):
        self.ensure_one()
        if self.digest_interval == 'none' or not self.digest_user_ids or self.digest_last == today:
            return False
        return (self.digest_interval == 'daily' or (self.digest_interval == 'weekly' and today.weekday() == 0)
                or (self.digest_interval == 'monthly' and today.day == 1))

    def action_send_digest(self):
        Mail = self.env['mail.mail'].sudo()
        for d in self:
            if not d.digest_user_ids:
                raise UserError(_('Choose who receives the digest of "%s".', d.name))
            for user in d.digest_user_ids.filtered('email'):
                body = d.with_user(user).with_company(user.company_id)._dsp_digest_html()
                Mail.create({'subject': _('%s – dashboard digest', d.name), 'body_html': body, 'email_to': user.email,
                             'email_from': (self.env.company.email or self.env.user.email or '').strip() or False,
                             'auto_delete': True})
            d.sudo().digest_last = fields.Date.context_today(d)
        return True

    @api.model
    def _cron_digest(self):
        today = fields.Date.context_today(self)
        for d in self.search([('digest_interval', '!=', 'none')]):
            if d._dsp_digest_due(today):
                d.action_send_digest()
