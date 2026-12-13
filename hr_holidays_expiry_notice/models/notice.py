# Copyright 2026 Pradip Rangvani
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0.html).

import hashlib
import io
import json
from xml.sax.saxutils import escape

from markupsafe import Markup
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools import email_split
from odoo.tools.binary import BinaryBytes
from odoo.tools.misc import formatLang


def _pdf(body, env):
    output = io.BytesIO()
    styles = getSampleStyleSheet()
    if 'NoticeVera' not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont('NoticeVera', 'Vera.ttf'))
    widths = pdfmetrics.getFont('NoticeVera').face.charWidths
    if any(ord(char) not in widths for char in body if not char.isspace()):
        raise UserError(env._('PDF cannot display all characters. Review the name and wording.'))
    paragraphs = []
    for index, line in enumerate(body.splitlines()):
        style = styles['Heading1' if index == 0 else 'BodyText']
        style.fontName = 'NoticeVera'
        style.spaceAfter = 10
        paragraphs.append(Paragraph(escape(line), style))
    SimpleDocTemplate(output).build(paragraphs)
    return output.getvalue()


class ExpiryNotice(models.Model):
    _name = 'leave.expiry.notice'
    _explanation = 'Keeps the personal letter, original figures and linked evidence.'
    _description = 'Personal leave expiry notice'
    _rec_name = 'name'
    _order = 'id desc'
    _one_wave = models.Constraint('unique(campaign_id,employee_id,wave)', 'This notice already exists.')

    name = fields.Char(required=True)
    company_id = fields.Many2one('res.company', required=True, index=True)
    campaign_id = fields.Many2one('leave.expiry.campaign', required=True, ondelete='restrict', index=True)
    employee_id = fields.Many2one('hr.employee', required=True, ondelete='restrict', index=True)
    department = fields.Char()
    wave = fields.Integer(required=True, string='Issue sequence')
    parent_id = fields.Many2one('leave.expiry.notice', ondelete='set null', index=True, string='Previous notice')
    purpose = fields.Selection([('initial', 'Initial'), ('supplement', 'Supplement'),
                                ('replacement', 'Replacement'), ('reminder', 'Reminder')])
    as_of = fields.Date(required=True)
    cutoff = fields.Date(required=True)
    channel = fields.Selection([('email', 'Email'), ('paper', 'Paper')], required=True)
    recipient = fields.Char(groups='hr_holidays.group_hr_holidays_user')
    figures = fields.Json(required=True)
    body = fields.Text(required=True)
    receipt_text = fields.Char(required=True)
    pdf = fields.Binary(attachment=False, required=True, groups='base.group_user')
    filename = fields.Char()
    digest = fields.Char(required=True)
    mail_checked = fields.Boolean(readonly=True, copy=False)
    mail_ref = fields.Integer(index=True, groups='base.group_no_one')
    event_ids = fields.One2many('leave.expiry.event', 'notice_id', groups='hr_holidays.group_hr_holidays_user')
    sent_on = fields.Date(compute='_compute_status', compute_sudo=True)
    confirmed_at = fields.Datetime(compute='_compute_status', compute_sudo=True)
    status = fields.Selection([('queued', 'Queued'), ('paper', 'Awaiting handover'), ('failed', 'Mail failed'),
                               ('unknown', 'Dispatch unknown'), ('bounced', 'Bounced'),
                               ('replaced', 'Replaced'), ('sent', 'Sent'), ('handed', 'Handed over'),
                               ('confirmed', 'Confirmed')],
                              compute='_compute_status', compute_sudo=True)
    can_confirm = fields.Boolean(compute='_compute_can_confirm')

    @api.depends_context('uid')
    @api.depends('employee_id.user_id', 'status')
    def _compute_can_confirm(self):
        for record in self:
            record.can_confirm = record.employee_id.user_id == self.env.user and record.status in ('sent', 'handed')

    @api.depends('event_ids.kind', 'event_ids.occurred_on')
    def _compute_status(self):
        for record in self:
            events = record.event_ids.sorted('id')
            issued = events.filtered(lambda e: e.kind in ('sent', 'handed'))
            confirmed = events.filtered(lambda e: e.kind == 'confirmed')
            record.sent_on = issued[:1].occurred_on if 'bounced' not in events.mapped('kind') else False
            record.confirmed_at = confirmed[:1].create_date
            record.status = events[-1:].kind or ('paper' if record.channel == 'paper' else 'queued')

    def write(self, vals):
        """Protect workflow fields and archived evidence."""
        if self:
            raise AccessError(self.env._('Archived notices cannot be changed.'))
        return super().write(vals)

    def unlink(self):
        """Keep the original evidence until scheduled retention cleanup."""
        if self:
            raise AccessError(self.env._('Archived notices cannot be deleted.'))
        return super().unlink()

    def _purge(self):
        self._sync_mail()
        eligible = self.filtered(lambda n: n.status != 'queued')
        super(ExpiryNotice, eligible).unlink()

    def _is_reminder(self):
        return self.purpose == 'reminder' or (not self.purpose and self.wave == 2)

    @api.model
    def _mailbox(self, employee):
        addresses = email_split(employee.work_email or '')
        if len(addresses) != 1 or not employee.user_id.active or employee.user_id.share:
            return False
        address = addresses[0]
        if self.env['hr.employee'].with_context(active_test=False).search_count([
            ('id', '!=', employee.id), ('work_email', 'ilike', address),
        ], limit=1):
            return False
        return address

    @api.model
    def _issue(self, campaign, employee, lines, today, wave, parent=None, purpose=None, paper=False):
        german = (employee.user_id.lang or employee.company_id.partner_id.lang or 'en_US').startswith('de')
        lang = campaign._german_defaults().env.lang if german else 'en_US'
        local = self.with_context(lang=lang)
        subject = local.env._('Leave expiry notice')
        date_label = local.env._('As of')
        deadline = local.env._('Expiry date')
        receipt = campaign.receipt_de if german else campaign.receipt_en
        parts = [subject, employee.name, f'{date_label} {today}', f'{deadline} {campaign.cutoff}']
        for line in lines:
            hours = line['unit'] == 'hour'
            left = line['remaining']
            risk = line['risk']
            unit = local.env._('hours') if hours else local.env._('days')
            detail = local.env._('%(left)s %(unit)s left, %(risk)s expiring',
                                 left=formatLang(local.env, left), unit=unit,
                                 risk=formatLang(local.env, risk))
            label = self.env['hr.work.entry.type'].browse(line['type_id']).with_context(lang=lang).name
            parts.append(f'{label}  {detail}')
        if any(line['risk'] for line in lines):
            parts.append(campaign.text_de if german else campaign.text_en)
        else:
            parts.append(local.env._('No leave shown here is at risk on this date.'))
        parts.append(receipt)
        body = '\n'.join(parts)
        content = _pdf(body, local.env)
        email = False if paper else self._mailbox(employee)
        digest = self._hash(body, lines, content)
        values = {
            'company_id': campaign.company_id.id, 'employee_id': employee.id, 'campaign_id': campaign.id,
            'name': f'{subject} / {employee.name} / {today}', 'department': employee.department_id.name,
            'parent_id': parent.id if parent else False,
            'purpose': purpose or ('supplement' if parent else 'initial'),
            'as_of': today, 'cutoff': campaign.cutoff, 'wave': wave, 'body': body, 'figures': lines,
            'channel': 'email' if email else 'paper', 'recipient': email, 'receipt_text': receipt,
            'digest': digest, 'pdf': BinaryBytes(content, filename='notice.pdf'),
            'filename': f'leave-{today}-{wave}.pdf',
        }
        notice = self.create(values)
        if email:
            attachment = self.env['ir.attachment'].create({
                'name': notice.filename, 'raw': BinaryBytes(content, filename=notice.filename),
                'res_model': self._name, 'res_id': notice.id,
                'mimetype': 'application/pdf', 'public': False,
            })
            mail = self.env['mail.mail'].create({
                'subject': subject, 'email_to': email, 'auto_delete': False,
                'body_html': Markup('<pre>%s</pre>') % body, 'attachment_ids': [fields.Command.link(attachment.id)],
            })
            super(ExpiryNotice, notice).write({'mail_ref': mail.id})
        return notice

    @staticmethod
    def _hash(body, lines, content):
        payload = json.dumps([body, lines], sort_keys=True, ensure_ascii=False).encode()
        return hashlib.sha256(b'v1' + len(payload).to_bytes(8, 'big') + payload + content).hexdigest()

    def _event(self, kind, day, method=False, timestamp=None):
        self.ensure_one()
        # The checked action fixes the notice, event type and authenticated actor.
        self.env['leave.expiry.event'].sudo().create({  # Append evidence for this checked notice only.
            'notice_id': self.id, 'kind': kind, 'occurred_on': day, 'method': method,
            'actor_id': self.env.uid, 'company_id': self.company_id.id,
            'occurred_at': timestamp or fields.Datetime.now(),
        })

    def _current_lines(self, day):
        campaign = self.campaign_id.with_company(self.company_id)
        employee = self.employee_id
        if campaign.state != 'active' or not campaign.send_on <= day < campaign.cutoff:
            return []
        if not employee.active or employee.company_id != self.company_id:
            return []
        if employee.departure_date and employee.departure_date <= day:
            return []
        data = campaign._allocation_data(employee, day)
        lines = campaign._figures(data[employee])
        if any(line['status'] == 'review' for line in lines):
            return []
        original = {line['type_id'] for line in self.figures}
        if not self._is_reminder():
            for previous in campaign._history(employee) - self:
                if previous.sent_on or previous.status in ('queued', 'unknown'):
                    original.difference_update(item['type_id'] for item in previous.figures)
        return [line for line in lines if line['type_id'] in original
                and (self._is_reminder() or line['status'] == 'due')]

    def _valid_snapshot(self, day):
        keys = ('type_id', 'remaining', 'risk', 'unit')
        current = self._current_lines(day)
        return sorted(tuple(row[k] for k in keys) for row in current) == sorted(
            tuple(row[k] for k in keys) for row in self.figures
        )

    def _sync_mail(self):
        pending = self.filtered(lambda n: n.channel == 'email' and not n.mail_checked)
        mails = {mail.id: mail for mail in self.env['mail.mail'].browse(pending.mapped('mail_ref')).exists()}
        for record in pending:
            mail = mails.get(record.mail_ref)
            if mail and mail.state == 'outgoing':
                continue
            if record.status == 'queued':
                failed = mail and mail.state in ('exception', 'cancel')
                record._event('failed' if failed else 'unknown', record.campaign_id._today())
            if mail:
                attachments = mail.attachment_ids.filtered(
                    lambda a: a.res_model == self._name and a.res_id == record.id)
                mail.unlink()
                attachments.exists().unlink()
            else:
                self.env['ir.attachment'].search([
                    ('res_model', '=', self._name), ('res_id', '=', record.id),
                    ('name', '=', record.filename), ('mimetype', '=', 'application/pdf'),
                ]).unlink()
            super(ExpiryNotice, record).write({'mail_checked': True})

    def action_bounce(self):
        """Record a verified return without losing the transport event."""
        self.ensure_one()
        self.check_access('read')
        if not self.env.user.has_group('hr_holidays.group_hr_holidays_manager') or self.status != 'sent':
            raise UserError(self.env._('Only an administrator can record a returned email.'))
        self.sudo()._sync_mail()  # Reconcile the administrator-selected mail only.
        self._event('bounced', self.campaign_id._today())

    def action_replace(self):
        """Create a linked paper replacement with current figures."""
        self.ensure_one()
        self.check_access('read')
        if not self.env.user.has_group('hr_holidays.group_hr_holidays_user'):
            raise AccessError(self.env._('A Time Off officer must review the replacement.'))
        if self.status not in ('paper', 'failed', 'bounced', 'unknown'):
            raise UserError(self.env._('Select an unresolved notice.'))
        record = self.sudo().with_context(  # Rebuild only this officer-reviewed letter.
            {}, allowed_company_ids=[self.company_id.id],
        )
        campaign = record.campaign_id
        today = campaign._today()
        lines = record._current_lines(today)
        if not lines:
            raise UserError(self.env._('Review the coverage. No current replacement can be issued.'))
        history = campaign._history(record.employee_id).filtered(lambda n: n.campaign_id == campaign)
        wave = max(history.mapped('wave')) + 1
        purpose = 'reminder' if self._is_reminder() else 'replacement'
        new = record._issue(campaign, record.employee_id, lines, today, wave, parent=record,
                            purpose=purpose, paper=True)
        self._event('replaced', today)
        return {'type': 'ir.actions.act_window', 'res_model': self._name, 'view_mode': 'form', 'res_id': new.id}

    def action_confirm(self):
        """Record one acknowledgment by the recipient."""
        self.ensure_one()
        self.check_access('read')
        if self.employee_id.user_id != self.env.user or not self.sent_on:
            raise AccessError(self.env._('Only the recipient can confirm an issued notice.'))
        if not self.confirmed_at:
            self._event('confirmed', fields.Date.context_today(self))

    def action_handover(self):
        """Open the officer handover form for a paper copy."""
        self.ensure_one()
        self.check_access('read')
        if not self.env.user.has_group('hr_holidays.group_hr_holidays_user') or self.status != 'paper':
            raise AccessError(self.env._('Select an outstanding paper delivery.'))
        return {
            'type': 'ir.actions.act_window', 'res_model': 'leave.expiry.handover', 'view_mode': 'form',
            'target': 'new', 'context': {'default_notice_id': self.id},
        }
