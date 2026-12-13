# Copyright 2026 Pradip Rangvani
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0.html).

from odoo import fields, models


class MailMail(models.Model):
    _inherit = 'mail.mail'

    def _send(self, auto_commit=False, raise_exception=False, smtp_session=None, alias_domain_id=False,
              mail_server=False, post_send_callback=None):
        # Recheck only module-owned envelopes immediately before transport.
        notices = self.env['leave.expiry.notice'].sudo().search([  # Match only this transport batch.
            ('mail_ref', 'in', self.ids),
        ])
        blocked = self.browse()
        for notice in notices:
            mail = self.browse(notice.mail_ref)
            if mail.state != 'outgoing':
                continue
            day = notice.campaign_id._today()
            if (notice.status != 'queued' or day != notice.as_of
                    or notice._mailbox(notice.employee_id) != notice.recipient
                    or mail.email_to != notice.recipient or not notice._valid_snapshot(day)):
                mail.cancel()
                blocked |= mail
        return super(MailMail, self - blocked)._send(
            auto_commit=auto_commit, raise_exception=raise_exception, smtp_session=smtp_session,
            alias_domain_id=alias_domain_id, mail_server=mail_server, post_send_callback=post_send_callback,
        )

    def _postprocess_sent_message(self, success_pids, success_emails, failure_reason=False, failure_type=None):
        # The transport timestamp is independent of later edits to the queue row.
        sent = self.filtered(lambda mail: mail.state == 'sent')
        if sent:
            notices = self.env['leave.expiry.notice'].sudo().search([  # Match only this transport batch.
                ('mail_ref', 'in', sent.ids),
            ])
            for notice in notices.filtered(lambda n: n.status == 'queued'):
                timestamp = fields.Datetime.now()
                notice._event('sent', notice.campaign_id._local_day(timestamp), timestamp=timestamp)
        return super()._postprocess_sent_message(
            success_pids, success_emails, failure_reason=failure_reason, failure_type=failure_type,
        )
