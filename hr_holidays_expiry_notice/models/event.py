# Copyright 2026 Pradip Rangvani
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0.html).

from odoo import fields, models
from odoo.exceptions import AccessError


class ExpiryEvent(models.Model):
    _name = 'leave.expiry.event'
    _explanation = 'Records a delivery or confirmation without changing the original letter.'
    _description = 'Leave notice evidence'
    _one_event = models.Constraint('unique(notice_id,kind)', 'This event was already recorded.')

    company_id = fields.Many2one('res.company', required=True, index=True)
    notice_id = fields.Many2one('leave.expiry.notice', required=True, ondelete='cascade', index=True)
    kind = fields.Selection([('sent', 'Sent'), ('failed', 'Failed'), ('handed', 'Handed over'),
                             ('unknown', 'Dispatch unknown'), ('bounced', 'Bounced'),
                             ('replaced', 'Replaced'), ('confirmed', 'Confirmed')], required=True)
    actor_id = fields.Many2one('res.users', required=True)
    occurred_at = fields.Datetime(readonly=True, string='Event time')
    occurred_on = fields.Date(required=True)
    method = fields.Char()

    def write(self, vals):
        """Protect workflow fields and archived evidence."""
        if self:
            raise AccessError(self.env._('Evidence cannot be changed.'))
        return super().write(vals)

    def unlink(self):
        """Keep the original evidence until scheduled retention cleanup."""
        if self:
            raise AccessError(self.env._('Evidence cannot be deleted.'))
        return super().unlink()
