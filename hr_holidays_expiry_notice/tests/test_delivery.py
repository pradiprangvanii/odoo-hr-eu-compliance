# Copyright 2026 Pradip Rangvani
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0.html).

import base64
from datetime import timedelta
from unittest.mock import patch

from odoo.tests import tagged

from .common import NoticeCase


@tagged('post_install', '-at_install')
class TestDelivery(NoticeCase):

    def test_ln_03_ln_04_ln_07_nfr_09_mail(self):
        notice = self.issue()
        data = base64.b64decode(notice.pdf)
        self.assertTrue(data.startswith(b'%PDF'))
        self.assertEqual(notice.digest, notice._hash(notice.body, notice.figures, data))
        self.assertFalse(notice.sent_on)
        mail = self.env['mail.mail'].browse(notice.mail_ref)
        self.assertEqual(mail.email_to, 'robin@example.invalid')
        self.assertEqual(mail.attachment_ids.raw, data)
        with patch.object(type(mail), 'send', autospec=True, side_effect=lambda rows: rows.write({'state': 'sent'})):
            mail.send()
            mail._postprocess_sent_message([], [mail.email_to])
        notice._sync_mail()
        notice.with_user(self.recipient).action_confirm()
        notice.with_user(self.recipient).action_confirm()
        self.assertTrue(notice.confirmed_at)
        self.assertEqual(len(notice.event_ids), 2)
        self.env['hr.leave.allocation'].search([
            ('employee_id', '=', self.employee.id), ('holiday_status_id', '=', self.kind.id),
        ]).action_refuse()
        self.allocate(self.employee, 4)
        self.campaign._scan(self.today + timedelta(days=6))
        self.assertEqual(notice.figures[0]['remaining'], 7)
        reminder = self.campaign.notice_ids - notice
        self.assertEqual(reminder.figures[0]['remaining'], 4)
        self.assertEqual(reminder.wave, 2)

    def test_ln_04_nfr_06_nfr_07_nfr_08_handover(self):
        self.recipient.lang = 'en_US'
        self.employee.work_email = False
        notice = self.issue()
        self.assertEqual(notice.channel, 'paper')
        self.assertIn(self.campaign.text_en, notice.body)
        self.env['leave.expiry.handover'].with_user(self.manager).create({
            'notice_id': notice.id, 'method': 'In person', 'day': self.today,
        }).action_record()
        self.assertEqual(notice.sent_on, self.today)
        self.campaign.with_user(self.manager).action_finish_campaign()
        self.campaign.write({'hold': True})
        with patch.object(type(self.campaign), '_today', return_value=self.today + timedelta(days=32)):
            self.campaign._cleanup_expired()
            self.assertTrue(notice.exists())
            self.campaign.write({'hold': False})
            self.campaign._cleanup_expired()
            self.assertFalse(notice.exists())

    def test_nfr_06_nfr_07_editable_wording(self):
        campaign = self.campaign.copy({'name': 'Second wording', 'text_en': 'Please use leave before expiry.'})
        self.recipient.lang = 'en_US'
        data = campaign._allocation_data(self.employee, self.today)
        lines = campaign._figures(data[self.employee])
        notice = self.env['leave.expiry.notice']._issue(campaign, self.employee, lines, self.today, 1)
        self.assertIn(campaign.text_en, notice.body)
        campaign.text_en = 'Updated wording'
        self.assertNotIn(campaign.text_en, notice.body)

    def test_ln_04_ln_05_cancelled_mail_stays_open(self):
        notice = self.issue()
        self.env['mail.mail'].browse(notice.mail_ref).cancel()
        self.campaign._scan(self.today)
        self.assertEqual(notice.status, 'failed')
        self.assertFalse(notice.sent_on)
        self.assertEqual(self.campaign.coverage_ids.status, 'due')
        self.assertEqual(self.campaign.notice_ids, notice)
        self.assertFalse(self.env['ir.attachment'].search_count([
            ('res_model', '=', notice._name), ('res_id', '=', notice.id),
        ]))

    def test_ln_03_ln_04_ln_07_no_user_and_zero(self):
        colleague = self.env['hr.employee'].create({
            'name': 'Toni Example', 'work_email': 'toni@example.invalid',
        })
        allocation = self.allocate(colleague, 3)
        first = self.issue()
        second = self.campaign.notice_ids - first
        self.assertEqual(second.channel, 'paper')
        self.assertNotIn(colleague.name, first.body)
        self.assertNotIn(self.employee.name, second.body)
        self.assertNotEqual(first.digest, second.digest)
        self.env['leave.expiry.handover'].with_user(self.manager).create({
            'notice_id': second.id, 'method': 'Office', 'day': self.today,
        }).action_record()
        allocation.action_refuse()
        self.campaign._scan(self.today + timedelta(days=6))
        self.assertEqual(self.campaign.notice_ids - first, second)
        self.assertNotIn(colleague, self.campaign.coverage_ids.employee_id)
