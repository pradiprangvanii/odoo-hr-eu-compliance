# Copyright 2026 Pradip Rangvani
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0.html).

from datetime import timedelta

from odoo import fields
from odoo.tests import tagged
from odoo.tests.common import TransactionCase, new_test_user


@tagged('post_install', '-at_install')
class NoticeCase(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.today = fields.Date.today()
        cls.cutoff = cls.today + timedelta(days=30)
        cls.manager = new_test_user(cls.env, login='notice_admin', groups='hr_holidays.group_hr_holidays_manager')
        cls.recipient = new_test_user(cls.env, login='notice_employee', groups='base.group_user')
        cls.employee = cls.env['hr.employee'].create({
            'name': 'Robin Example', 'user_id': cls.recipient.id, 'work_email': 'robin@example.invalid',
        })
        cls.kind = cls.env['hr.work.entry.type'].create({
            'name': 'Notice test days', 'code': 'LNTEST', 'count_as': 'absence',
            'unit_of_measure': 'day', 'request_unit': 'day',
            'requires_allocation': True, 'allocation_validation_type': 'no_validation',
        })
        cls.campaign = cls.env['leave.expiry.campaign'].create({
            'name': 'Year end', 'type_ids': [fields.Command.set(cls.kind.ids)], 'send_on': cls.today,
            'cutoff': cls.cutoff, 'owner_id': cls.manager.id, 'retention': 30, 'interval': 5,
        })
        cls.campaign.with_user(cls.manager).action_activate()
        cls.allocate(cls.employee)

    @classmethod
    def allocate(cls, employee, amount=7, cutoff=None, kind=None):
        allocation = cls.env['hr.leave.allocation'].create({
            'name': 'Annual entitlement', 'employee_id': employee.id, 'work_entry_type_id': (kind or cls.kind).id,
            'date_from': cls.today, 'date_to': cutoff or cls.cutoff, 'number_of_days': amount,
        })
        if allocation.state != 'validate':
            allocation.action_approve()
        return allocation

    def issue(self):
        self.campaign._scan(self.today)
        return self.campaign.notice_ids.filtered(lambda n: n.employee_id == self.employee)
