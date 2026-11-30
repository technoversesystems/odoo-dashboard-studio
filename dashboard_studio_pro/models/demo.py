"""Demo dashboards (loaded with demo data, or by hand: env['dsp.dashboard']._dsp_demo())."""
from odoo import api, models


class DspDashboard(models.Model):
    _inherit = 'dsp.dashboard'

    @api.model
    def _dsp_demo(self):
        """One ready-made dashboard per installed app, sharing link off, nothing sent."""
        W = self.env['dsp.template.wizard']
        made = self.browse()
        for key, _name in W._template_selection():
            from .templates import TEMPLATES
            if not self.search_count([('name', '=', TEMPLATES[key]['name'])]):
                made |= W._build(key)
        for i, d in enumerate(made.sorted(lambda d: d.name != 'Sales')):
            d.sequence = i + 1
        return made
