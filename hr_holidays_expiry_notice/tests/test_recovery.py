# Copyright 2026 Pradip Rangvani
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0.html).

from datetime import timedelta
from unittest.mock import patch

from psycopg2 import IntegrityError

from odoo import fields
from odoo.exceptions import UserError, ValidationError
from odoo.tests import tagged
from odoo.tools import mute_logger

from .common import NoticeCase


@tagged('post_install', '-at_install')
class TestRecovery(NoticeCase):

    def _paper(self):
        self.employee.work_email = False
        return self.issue()

    def _hand(self, notice, day):
        wizard = self.env['leave.expiry.handover'].with_user(self.manager).create({
            'notice_id': notice.id, 'method': 'Office', 'day': day,
        })
        wizard.action_record()
        wizard.action_record()

    def test_ln_04_next_day_and_ln_05_replacement_campaign(self):
        first = self._paper()
        tomorrow = self.today + timedelta(days=1)
        with patch.object(type(self.campaign), '_today', return_value=tomorrow):
            self._hand(first, tomorrow)
            first.with_user(self.recipient).action_confirm()
            self.assertEqual(first.as_of, self.today)
            self.assertEqual(first.sent_on, tomorrow)
            self.assertEqual(len(first.event_ids), 2)
            self.campaign.with_user(self.manager).action_finish_campaign()
            replacement = self.campaign.copy()
            replacement.with_user(self.manager).action_activate()
            replacement._scan(tomorrow)
            self.assertFalse(replacement.notice_ids)
            self.assertEqual(replacement.coverage_ids.status, 'covered')

    def test_ln_04_revalidate_and_replace(self):
        first = self._paper()
        self.allocate(self.employee, 2)
        with self.assertRaises(UserError):
            self._hand(first, self.today)
        new_id = first.with_user(self.manager).action_replace()['res_id']
        copy = first.browse(new_id)
        self.assertEqual(copy.parent_id, first)
        self.assertEqual(first.status, 'replaced')
        self.assertEqual(first.figures[0]['remaining'], 7)
        self.assertEqual(copy.figures[0]['remaining'], 9)
        self._hand(copy, self.today)
        self.assertEqual(copy.status, 'handed')

    def test_ln_03_expired_queue_and_reissue(self):
        notice = self.issue()
        mail = self.env['mail.mail'].browse(notice.mail_ref)
        tomorrow = self.today + timedelta(days=1)
        with patch.object(type(self.campaign), '_today', return_value=tomorrow):
            mail._send()
            self.assertEqual(mail.state, 'cancel')
            self.campaign.with_user(self.manager).action_reconcile()
            self.assertEqual(notice.status, 'failed')
            copy = notice.with_user(self.manager).action_replace()
            self._hand(notice.browse(copy['res_id']), tomorrow)

    def test_ln_04_missing_queue_during_pause(self):
        notice = self.issue()
        self.env['mail.mail'].browse(notice.mail_ref).unlink()
        admin = self.campaign.with_user(self.manager)
        admin.action_pause()
        admin.action_reconcile()
        admin.action_reconcile()
        self.assertEqual(notice.status, 'unknown')
        self.assertFalse(notice.sent_on)
        self.assertEqual(len(notice.event_ids), 1)

    def test_ln_04_verified_bounce(self):
        notice = self.issue()
        mail = self.env['mail.mail'].browse(notice.mail_ref)
        mail.write({'state': 'sent'})
        mail._postprocess_sent_message([], [mail.email_to])
        mail.write({'subject': 'Changed after dispatch'})
        self.assertEqual(notice.sent_on, self.today)
        notice.with_user(self.manager).action_bounce()
        self.assertFalse(notice.sent_on)
        self.assertEqual(notice.event_ids.mapped('kind'), ['sent', 'bounced'])

    def test_ln_03_personal_mailbox(self):
        self.env['hr.employee'].create({'name': 'Second recipient', 'work_email': self.employee.work_email.upper()})
        self.assertEqual(self.issue().channel, 'paper')

    def test_ln_03_unrenderable_name(self):
        self.employee.name = '王明'
        self.assertFalse(self.issue())
        self.assertEqual(self.campaign.coverage_ids.status, 'review')
        self.assertIn('PDF', self.campaign.coverage_ids.label)

    def test_ln_02_raw_expiry_and_stable_rows(self):
        self.campaign.action_preview()
        rows = self.campaign.coverage_ids
        self.campaign.action_preview()
        self.assertEqual(rows, self.campaign.coverage_ids)
        data = self.campaign._allocation_data(self.employee, self.today)[self.employee]
        data[0][1]['expiry_date'] = self.cutoff + timedelta(days=365)
        self.assertEqual(self.campaign._figures(data)[0]['status'], 'review')

    def test_ln_05_supplement(self):
        other = self.kind.copy({'name': 'Extra leave', 'code': 'LNEXTRA'})
        self.campaign.with_user(self.manager).action_pause()
        campaign = self.campaign.copy({'type_ids': [fields.Command.set((self.kind | other).ids)]})
        campaign.with_user(self.manager).action_activate()
        self.employee.work_email = False
        campaign._scan(self.today)
        first = campaign.notice_ids
        self._hand(first, self.today)
        self.allocate(self.employee, 2, kind=other)
        campaign._scan(self.today)
        campaign._scan(self.today)
        second = campaign.notice_ids - first
        self.assertEqual(second.parent_id, first)
        self.assertEqual(second.purpose, 'supplement')
        self.assertEqual([x['type_id'] for x in second.figures], other.ids)

    def test_ln_06_warning_window(self):
        self.campaign.with_user(self.manager).action_pause()
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            self.campaign.copy({'lead': 0})
        campaign = self.campaign.copy({'send_on': self.today + timedelta(days=1)})
        campaign.with_user(self.manager).action_activate()
        campaign._scan(self.today)
        self.assertFalse(campaign.warned)
        campaign._scan(campaign.send_on)
        self.assertTrue(campaign.warned)

    def test_nfr_08_late_receipt(self):
        paper = self._paper()
        self._hand(paper, self.today)
        self.campaign.with_user(self.manager).action_finish_campaign()
        late = self.today + timedelta(days=29)
        paper._event('confirmed', late)
        with patch.object(type(self.campaign), '_today', return_value=late + timedelta(days=30)):
            self.campaign._cleanup_expired()
            self.assertTrue(paper.exists())
        with patch.object(type(self.campaign), '_today', return_value=late + timedelta(days=31)):
            self.campaign._cleanup_expired()
            self.assertFalse(paper.exists())

    def test_ln_06_batch_progress(self):
        second = self.campaign.copy({'year': self.campaign.year + 1})
        second.with_user(self.manager).action_activate()
        cron = self.env['ir.cron']
        campaigns = self.env['leave.expiry.campaign']
        with patch.object(type(campaigns), '_scan', autospec=True,
                          side_effect=lambda record, today: record.id == self.campaign.id), \
                patch.object(type(cron), '_commit_progress', return_value=30) as progress:
            campaigns.with_context(ir_cron_progress_id=1)._cron_scan()
        self.assertEqual(progress.call_args.kwargs['remaining'], 1)

    def test_ln_05_batch_boundary(self):
        people = self.env['hr.employee'].create([{'name': f'Batch {i}'} for i in range(81)])
        campaign = type(self.campaign)

        def eligible(record, today, after, limit):
            self.assertEqual(limit, 81)
            return people.filtered(lambda person: person.id > after)[:limit]

        with patch.object(campaign, '_eligible', autospec=True, side_effect=eligible):
            self.assertTrue(self.campaign._scan(self.today))
            self.assertEqual(self.campaign.cursor_id, people[79].id)
            self.assertFalse(self.campaign._scan(self.today))
            self.assertEqual(self.campaign.cursor_id, 0)

    @mute_logger('odoo.sql_db')
    def test_ln_01_duplicate_reservation(self):
        second = self.campaign.copy()
        with self.assertRaises(UserError):
            second.with_user(self.manager).action_activate()
        with self.assertRaises(IntegrityError), self.env.cr.savepoint():
            self.env['leave.expiry.slot'].create({
                'campaign_id': second.id, 'company_id': second.company_id.id, 'year': second.year,
                'cutoff': second.cutoff, 'type_id': self.kind.id,
            })

    def test_ln_04_sent_without_timestamp(self):
        notice = self.issue()
        self.env['mail.mail'].browse(notice.mail_ref).write({'state': 'sent'})
        notice._sync_mail()
        self.assertEqual(notice.status, 'unknown')
        self.assertFalse(notice.sent_on)

    def test_ln_07_zero_risk_wording(self):
        self.recipient.lang = 'en_US'
        first = self._paper()
        lines = [dict(first.figures[0], risk=0, status='safe')]
        reminder = first._issue(self.campaign, self.employee, lines, self.today, 2, parent=first, purpose='reminder')
        self.assertIn('No leave shown here is at risk', reminder.body)
        self.assertNotIn(self.campaign.text_en, reminder.body)

    def test_ln_02_mixed_ambiguity(self):
        extra = self.kind.copy({'name': 'Other leave', 'code': 'LNOTHER'})
        self.campaign.with_user(self.manager).action_pause()
        campaign = self.campaign.copy({'type_ids': [fields.Command.set((self.kind | extra).ids)]})
        campaign.with_user(self.manager).action_activate()
        self.allocate(self.employee, 2, self.today + timedelta(days=5), extra)
        campaign._scan(self.today)
        self.assertFalse(campaign.notice_ids)
        self.assertEqual(set(campaign.coverage_ids.mapped('status')), {'due', 'review'})
