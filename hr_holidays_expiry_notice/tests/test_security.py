# Copyright 2026 Pradip Rangvani
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0.html).

from odoo import fields
from odoo.exceptions import AccessError
from odoo.tests import tagged
from odoo.tests.common import new_test_user

from .common import NoticeCase


@tagged('post_install', '-at_install')
class TestSecurity(NoticeCase):

    def test_ln_08_nfr_02_nfr_03_access(self):
        notice = self.issue()
        peer = new_test_user(self.env, login='notice_peer', groups='base.group_user')
        with self.assertRaises(AccessError):
            notice.with_user(peer).read(['body'])
        supervisor = self.env['hr.employee'].create({'name': 'Team lead', 'user_id': peer.id})
        self.employee.parent_id = supervisor
        self.assertTrue(notice.with_user(peer).read(['pdf']))
        with self.assertRaises(AccessError):
            notice.with_user(peer).action_confirm()
        self.assertTrue(notice.with_user(self.manager).read(['body']))
        with self.assertRaises(AccessError):
            notice.with_user(self.manager).write({'body': 'changed'})
        with self.assertRaises(AccessError):
            notice.with_user(self.manager).unlink()
        other = self.env['res.company'].create({'name': 'Other Example'})
        officer = new_test_user(self.env, login='notice_other', groups='hr_holidays.group_hr_holidays_user',
                                company_id=other.id, company_ids=[fields.Command.set(other.ids)])
        with self.assertRaises(AccessError):
            notice.with_user(officer).read(['body'])
