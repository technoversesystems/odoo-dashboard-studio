import json

from markupsafe import Markup
from werkzeug.exceptions import NotFound

from odoo import http
from odoo.http import content_disposition, request
from odoo.tools import consteq


class DashboardStudio(http.Controller):

    @http.route('/dashboard/xlsx/<int:dashboard_id>', type='http', auth='user')
    def dsp_xlsx(self, dashboard_id, **kw):
        dash = request.env['dsp.dashboard'].browse(dashboard_id).exists()
        if not dash:
            raise NotFound()
        dash.check_access_rights('read')
        dash.check_access_rule('read')
        content = dash.dsp_xlsx()
        name = '%s.xlsx' % (dash.name or 'dashboard')
        return request.make_response(content, headers=[
            ('Content-Type', 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'),
            ('Content-Disposition', content_disposition(name))])

    @http.route('/dashboard/app', type='http', auth='user', sitemap=False)
    def dsp_app(self, dashboard_id=None, preset=None, **kw):
        Dash = request.env['dsp.dashboard']
        boards = Dash.search([])
        dash = boards.filtered(lambda d: str(d.id) == str(dashboard_id))[:1] or boards[:1]
        data = dash.dsp_data({'preset': preset or dash.date_preset}) if dash else {'items': [], 'presets': [], 'preset': 'all'}
        return request.render('dashboard_studio_pro.dsp_share_page', {
            'dash': dash, 'data': data, 'boards': boards, 'app': True,
            'data_json': Markup(json.dumps(data, default=str).replace('</', '<\\/'))})

    @http.route('/dashboard/share/<int:dashboard_id>/<string:token>', type='http', auth='public', sitemap=False)
    def dsp_share(self, dashboard_id, token, **kw):
        dash = request.env['dsp.dashboard'].sudo().browse(dashboard_id).exists()
        if not dash or not dash.share_token or not dash.share_user_id or not consteq(dash.share_token, token):
            raise NotFound()
        user = dash.share_user_id
        data = dash.with_user(user).with_company(user.company_id).dsp_data({'preset': dash.date_preset})
        return request.render('dashboard_studio_pro.dsp_share_page', {
            'dash': dash, 'data': data, 'data_json': Markup(json.dumps(data, default=str).replace('</', '<\\/'))})
