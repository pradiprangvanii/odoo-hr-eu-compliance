# Copyright 2026 Pradip Rangvani
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0.html).

from odoo import fields, models
from odoo.exceptions import UserError


class ExpiryHandover(models.TransientModel):
    _name = 'leave.expiry.handover'
    _explanation = 'Collects the actual date and method when an officer delivers a paper letter.'
    _description = 'Record paper handover'

    notice_id = fields.Many2one('leave.expiry.notice', required=True, ondelete='cascade')
    company_id = fields.Many2one(related='notice_id.company_id', store=True)
    day = fields.Date(required=True, default=fields.Date.context_today)
    method = fields.Char(required=True)

    def action_record(self):
        """Validate the handover against the figures on the actual delivery date."""
        self.ensure_one()
        self.check_access('write')
        notice = self.notice_id
        if notice.status == 'handed' and self.env.user.has_group('hr_holidays.group_hr_holidays_user'):
            return {'type': 'ir.actions.act_window_close'}
        notice.action_handover()
        campaign = notice.campaign_id
        today = campaign._today()
        if not notice.as_of <= self.day <= today or campaign.state != 'active' or not self.method.strip():
            raise UserError(self.env._('Enter the actual handover date and method during the campaign.'))
        scoped = notice.sudo().with_context(  # Recheck the selected recipient in the approved company.
            {}, allowed_company_ids=[campaign.company_id.id],
        )
        if not scoped._valid_snapshot(self.day):
            raise UserError(self.env._('The figures changed. Review coverage and print a replacement.'))
        notice._event('handed', self.day, self.method)
        return {'type': 'ir.actions.act_window_close'}
