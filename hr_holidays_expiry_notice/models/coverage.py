# Copyright 2026 Pradip Rangvani
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0.html).

from odoo import fields, models


class ExpiryCoverage(models.Model):
    _name = 'leave.expiry.coverage'
    _explanation = 'Shows the latest leave balance and outstanding delivery for an employee and type.'
    _description = 'Leave expiry coverage'
    _rec_name = 'employee_id'

    campaign_id = fields.Many2one('leave.expiry.campaign', required=True, ondelete='cascade', index=True)
    company_id = fields.Many2one('res.company', required=True, index=True)
    employee_id = fields.Many2one('hr.employee', required=True, index=True, ondelete='cascade')
    type_id = fields.Many2one('hr.work.entry.type')
    label = fields.Char()
    checked_on = fields.Date()
    remaining = fields.Float()
    risk = fields.Float(string='Expiring')
    unit = fields.Selection([('day', 'Days'), ('hour', 'Hours')])
    status = fields.Selection([('due', 'Outstanding'), ('covered', 'Sent'), ('review', 'Needs review'),
                               ('safe', 'No expiry')], required=True)
