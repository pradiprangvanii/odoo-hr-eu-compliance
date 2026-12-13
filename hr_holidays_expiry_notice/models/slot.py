# Copyright 2026 Pradip Rangvani
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0.html).

from odoo import fields, models


class ExpirySlot(models.Model):
    _name = 'leave.expiry.slot'
    _description = 'Active leave expiry campaign reservation'
    _rec_name = 'campaign_id'

    campaign_id = fields.Many2one('leave.expiry.campaign', required=True, ondelete='cascade')
    company_id = fields.Many2one('res.company', required=True, index=True, ondelete='cascade')
    year = fields.Integer(required=True)
    cutoff = fields.Date(required=True)
    type_id = fields.Many2one('hr.leave.type', required=True, ondelete='cascade')

    _sql_constraints = [
        ('active_type', 'unique(company_id, year, cutoff, type_id)',
         'This leave type already has an active campaign.'),
    ]
