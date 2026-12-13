# Copyright 2026 Pradip Rangvani
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0.html).

import logging
from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

_logger = logging.getLogger(__name__)


class ExpiryCampaign(models.Model):
    _name = 'leave.expiry.campaign'
    _explanation = 'Selects eligible employees and schedules dated leave letters for one company.'
    _description = 'Leave expiry campaign'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _check_company_auto = True

    name = fields.Char(required=True)
    company_id = fields.Many2one('res.company', required=True, default=lambda self: self.env.company, index=True)
    owner_id = fields.Many2one('res.users', required=True, default=lambda self: self.env.user, check_company=True)
    year = fields.Integer(required=True, default=lambda self: fields.Date.today().year)
    type_ids = fields.Many2many('hr.work.entry.type', required=True,
                                domain=[('requires_allocation', '=', True), ('time_off_selectable', '=', True)])
    send_on = fields.Date(required=True)
    cutoff = fields.Date(required=True)
    interval = fields.Integer(default=30, required=True, string='Reminder days')
    lead = fields.Integer(default=30, required=True, string='Warning days')
    retention = fields.Integer(string='Retention days after closure or last event', required=True)
    hold = fields.Boolean(string='Suspend cleanup')
    state = fields.Selection([('draft', 'Draft'), ('active', 'Active'), ('paused', 'Paused'), ('closed', 'Closed')],
                             default='draft', required=True, copy=False, readonly=True)
    closed_on = fields.Date(readonly=True, copy=False)
    warned = fields.Boolean(readonly=True, copy=False)
    cursor_id = fields.Integer(readonly=True, copy=False)
    text_en = fields.Text(required=True, default='Please request your leave in time. Unused days or hours shown '
                          'as expiring may expire on the date shown.')
    text_de = fields.Text(required=True, default=lambda self: self._german_defaults().env._(
        'Please request your leave in time. Unused days or hours shown as expiring may expire on the date shown.'))
    receipt_en = fields.Char(default='I confirm receipt of this notice.', required=True)
    receipt_de = fields.Char(default=lambda self: self._german_defaults().env._(
        'I confirm receipt of this notice.'), required=True)
    coverage_ids = fields.One2many('leave.expiry.coverage', 'campaign_id', readonly=True)
    notice_ids = fields.One2many('leave.expiry.notice', 'campaign_id', readonly=True)

    def _german_defaults(self):
        languages = self.env['res.lang']
        lang = languages._get_code('de_DE') or languages._get_code('de_AT') or 'en_US'
        return self.with_context(lang=lang)

    @api.constrains('type_ids', 'send_on', 'cutoff', 'interval', 'lead', 'retention', 'year', 'owner_id')
    def _check_policy(self):
        for rec in self:
            if rec.send_on >= rec.cutoff or rec.interval <= 0 or rec.lead <= 0 or rec.retention <= 0 or rec.year < 1:
                raise ValidationError(self.env._('Check dates, year, reminder, warning and retention periods.'))
            if not rec.type_ids or any(not t.requires_allocation for t in rec.type_ids):
                raise ValidationError(self.env._('Select allocated time off types.'))
            if not all(text.strip() for text in (rec.text_en, rec.text_de, rec.receipt_en, rec.receipt_de)):
                raise ValidationError(self.env._('Complete the wording in both languages.'))
            if not rec.owner_id.has_group('hr_holidays.group_hr_holidays_user'):
                raise ValidationError(self.env._('Assign a Time Off officer.'))

    @api.model_create_multi
    def create(self, vals_list):
        """Start campaigns in draft regardless of supplied workflow values."""
        for vals in vals_list:
            vals.update(state='draft', warned=False, closed_on=False, cursor_id=0)
        return super().create(vals_list)

    def write(self, vals):
        """Protect workflow fields and archived evidence."""
        if set(vals) & {'state', 'warned', 'closed_on', 'cursor_id', 'coverage_ids', 'notice_ids'}:
            raise UserError(self.env._('Use campaign actions.'))
        if 'hold' in vals and not self.env.user.has_group('hr_holidays.group_hr_holidays_manager'):
            raise UserError(self.env._('Only administrators can change a retention hold.'))
        if set(vals) - {'hold'} and any(c.state != 'draft' for c in self):
            raise UserError(self.env._('Only drafts can be edited.'))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_draft(self):
        if any(c.state != 'draft' for c in self):
            raise UserError(self.env._('Keep activated campaigns.'))

    def _authorize(self):
        self.ensure_one()
        self.check_access('write')
        if not self.env.user.has_group('hr_holidays.group_hr_holidays_manager'):
            raise UserError(self.env._('A Time Off administrator must approve this action.'))

    def action_activate(self):
        """Reserve the selected leave types and start scanning."""
        self._authorize()
        if self.state not in ('draft', 'paused'):
            raise UserError(self.env._('Select a draft or paused campaign.'))
        self._check_policy()
        if self.search_count([('company_id', '=', self.company_id.id), ('state', '=', 'active'),
                              ('year', '=', self.year), ('cutoff', '=', self.cutoff),
                              ('type_ids', 'in', self.type_ids.ids)]):
            raise UserError(self.env._('An active campaign already covers these dates and types.'))
        # A unique row per type also serializes concurrent activations.
        self.env['leave.expiry.slot'].sudo().create([{  # Reserve only the approved campaign types.
            'campaign_id': self.id, 'company_id': self.company_id.id,
            'year': self.year, 'cutoff': self.cutoff, 'type_id': kind.id,
        } for kind in self.type_ids])
        super().write({'state': 'active', 'cursor_id': 0})

    def _release_slots(self):
        slots = self.env['leave.expiry.slot'].sudo()  # Release this administrator-approved campaign only.
        slots.search([('campaign_id', '=', self.id)]).unlink()

    def action_reconcile(self):
        """Check pending email outcomes, including during a pause."""
        self._authorize()
        self.notice_ids.sudo()._sync_mail()  # Only the approved campaign's outgoing mail.

    def action_pause(self):
        """Stop issuing notices and release the campaign reservations."""
        self._authorize()
        if self.state == 'active':
            self._release_slots()
            super().write({'state': 'paused'})

    def action_finish_campaign(self):
        """Close a campaign once its mail queue is settled."""
        self._authorize()
        if self.state in ('active', 'paused'):
            self.action_reconcile()
            if any(notice.status == 'queued' for notice in self.notice_ids):
                raise UserError(self.env._('Wait for queued mail to finish before closing.'))
            self._release_slots()
            super().write({'state': 'closed', 'closed_on': self._today()})

    def _today(self):
        return fields.Date.context_today(self.with_context(tz=self.company_id.tz or 'UTC'))

    def action_preview(self):
        """Refresh coverage without issuing notices."""
        self.ensure_one()
        self.check_access('write')
        if self.state == 'closed':
            raise UserError(self.env._('This campaign is closed.'))
        # Refresh only the authorised company and omit caller-provided balance context.
        campaign = self.sudo().with_context(  # Limit balance reads to the selected company.
            {}, allowed_company_ids=[self.company_id.id],
        )
        campaign._scan(campaign._today(), preview=True)

    def _eligible(self, today, after=0, limit=None):
        return self.env['hr.employee'].search([
            ('company_id', '=', self.company_id.id), ('active', '=', True), ('id', '>', after),
            '|', ('departure_date', '=', False), ('departure_date', '>', today),
        ], order='id', limit=limit)

    def _allocation_data(self, employees, today, types=None):
        # The dashboard formats dates for display. Verify its answer against the native raw date.
        types = types or self.type_ids
        data = types.get_allocation_data(employees, today)
        consumed, _extra = employees._get_consumed_leaves(types, today)
        for employee in employees:
            for _label, info, _required, type_id in data[employee]:
                if not info['closest_allocation_expire']:
                    continue
                kind = types.browse(type_id)
                amounts = consumed[employee][kind]
                unit = 'hours' if kind.unit_of_measure == 'hour' else 'days'
                balance_key = f'{unit}_virtual_remaining_leaves'
                valid = self.env['hr.leave.allocation'].browse([
                    alloc.id for alloc, values in amounts.items()
                    if alloc and alloc.date_from <= today and (not alloc.date_to or alloc.date_to >= today)
                    and values[balance_key] > 0
                ])
                expiry, count = types._get_closest_expiring_leaves_date_and_count(valid, amounts, today, unit)
                if round(count, 2) == info['closest_allocation_remaining']:
                    info['expiry_date'] = expiry
        return data

    def _figures(self, data):
        lines = []
        for label, info, required, type_id in data:
            left = info['virtual_remaining_leaves']
            if left <= 0:
                continue
            risk = info['closest_allocation_remaining']
            expiry = info['closest_allocation_expire']
            matched = info.get('expiry_date') == self.cutoff
            status = 'due' if matched and 0 < risk <= left else 'review'
            if not expiry and not risk:
                status = 'safe'
            lines.append({
                'type_id': type_id, 'label': label, 'remaining': left, 'risk': risk if matched else 0,
                'unit': 'hour' if info['unit_of_measure'] == 'hour' else 'day', 'status': status,
            })
        return lines

    def _history(self, employees):
        return self.env['leave.expiry.notice'].search([
            ('company_id', '=', self.company_id.id), ('campaign_id.year', '=', self.year),
            ('employee_id', 'in', employees.ids), ('cutoff', '=', self.cutoff),
        ], order='id')

    def _refresh_lines(self, employee, lines, today, previous):
        existing = {row.type_id.id: row for row in previous}
        for line in lines:
            row = existing.pop(line['type_id'], None)
            values = dict(line, checked_on=today)
            if row:
                changes = {key: value for key, value in values.items() if key != 'type_id' and row[key] != value}
                if changes:
                    row.write(changes)
            else:
                self.env['leave.expiry.coverage'].create(dict(
                    values, campaign_id=self.id, employee_id=employee.id, company_id=self.company_id.id,
                ))
        for row in existing.values():
            row.unlink()

    def _process_employee(self, employee, lines, today, preview, history, previous):
        delivered = history.filtered('sent_on')
        covered = {item['type_id'] for notice in delivered for item in notice.figures}
        reserved = {item['type_id'] for n in history if n.status in ('queued', 'unknown')
                    or (n.campaign_id == self and n.status in ('paper', 'failed', 'bounced'))
                    for item in n.figures}
        for line in lines:
            if line['status'] == 'due' and line['type_id'] in covered:
                line['status'] = 'covered'
        self._refresh_lines(employee, lines, today, previous)
        if preview or not self.send_on <= today < self.cutoff or any(x['status'] == 'review' for x in lines):
            return
        due = [line for line in lines if line['status'] == 'due' and line['type_id'] not in reserved]
        current = history.filtered(lambda n: n.campaign_id == self)
        wave = max(current.mapped('wave'), default=0) + 1
        if due:
            current._issue(self, employee, due, today, wave, parent=history[-1:])
            wave += 1
        for first in delivered.filtered(lambda n: n.campaign_id == self and not n._is_reminder()):
            if today < first.sent_on + timedelta(days=self.interval):
                continue
            if any(n._is_reminder() and (n.parent_id == first or not n.parent_id) for n in current):
                continue
            original = {item['type_id'] for item in first.figures}
            remaining = [line for line in lines if line['type_id'] in original]
            if remaining:
                current._issue(self, employee, remaining, today, wave, parent=first, purpose='reminder')
                wave += 1

    def _scan(self, today, preview=False):
        if not preview:
            self.env['leave.expiry.notice'].search([
                ('campaign_id', '=', self.id), ('channel', '=', 'email'), ('mail_checked', '=', False),
            ])._sync_mail()
        coverage = self.env['leave.expiry.coverage']
        coverage.search([
            ('campaign_id', '=', self.id), '|', '|', ('employee_id.active', '=', False),
            ('employee_id.company_id', '!=', self.company_id.id), ('employee_id.departure_date', '<=', today),
        ]).unlink()
        after = 0 if preview else self.cursor_id
        while True:
            batch = self._eligible(today, after, 81)
            subset = batch[:80]
            more = len(batch) > 80
            if subset:
                data = self._allocation_data(subset, today)
                notices = self._history(subset).grouped('employee_id')
                previous = coverage.search([
                    ('campaign_id', '=', self.id), ('employee_id', 'in', subset.ids),
                ]).grouped('employee_id')
                for employee in subset:
                    try:
                        with self.env.cr.savepoint():
                            self._process_employee(
                                employee, self._figures(data[employee]), today, preview,
                                notices.get(employee, self.env['leave.expiry.notice']),
                                previous.get(employee, coverage),
                            )
                    except UserError as error:
                        if preview:
                            raise
                        self._flag_error(employee, today, str(error))
            after = subset[-1].id if more else 0
            if not preview or not more:
                break
        if not preview:
            if self.cursor_id != after:
                super().write({'cursor_id': after})
            if not more:
                self._warn(today)
        return more

    def _flag_error(self, employee, today, label):
        self.env['leave.expiry.coverage'].search([
            ('campaign_id', '=', self.id), ('employee_id', '=', employee.id),
        ]).unlink()
        self.env['leave.expiry.coverage'].create({
            'campaign_id': self.id, 'employee_id': employee.id, 'company_id': self.company_id.id,
            'status': 'review', 'checked_on': today, 'label': label,
        })

    def _warn(self, today):
        if self.warned or today < self.send_on or (self.cutoff - today).days > self.lead:
            return
        if today >= self.cutoff:
            return
        if not self.owner_id.active or not self.owner_id.has_group('hr_holidays.group_hr_holidays_user'):
            return
        missing = self.env['leave.expiry.coverage'].search_count([
            ('campaign_id', '=', self.id), ('status', 'in', ['due', 'review']),
        ], limit=1)
        if missing:
            self.activity_schedule('mail.mail_activity_data_todo', user_id=self.owner_id.id,
                                   summary=self.env._('Review uncovered leave before expiry'),
                                   note=self.env._('See the outstanding employees in the campaign coverage list.'),
                                   date_deadline=self.cutoff)
            super().write({'warned': True})

    @api.model
    def _cron_scan(self):
        campaigns = self.search([('state', '=', 'active')], order='cursor_id desc, id')
        remaining = len(campaigns)
        for record in campaigns:
            campaign = record.with_company(record.company_id)
            try:
                with self.env.cr.savepoint():
                    more = campaign._scan(campaign._today())
            # Isolate a failing company and report it without suppressing later campaigns.
            except Exception:
                _logger.exception('Leave expiry campaign %s failed', campaign.id)
                more = False
            remaining -= int(not more)
            if self.env.context.get('ir_cron_progress_id'):
                if not self.env['ir.cron']._commit_progress(1, remaining=remaining):
                    break

    @api.autovacuum
    def _cleanup_expired(self):
        for campaign in self.search([('state', '=', 'closed'), ('hold', '=', False)]):
            campaign.notice_ids._sync_mail()
            anchor = campaign.closed_on
            for event in campaign.notice_ids.event_ids:
                anchor = max(anchor, event.occurred_on, campaign._local_day(event.occurred_at or event.create_date))
            if anchor + timedelta(days=campaign.retention) < campaign._today():
                campaign.notice_ids._purge()
                campaign.coverage_ids.unlink()
                campaign.activity_unlink(['mail.mail_activity_data_todo'])

    def _local_day(self, timestamp):
        local = self.with_context(tz=self.company_id.tz or 'UTC')
        return fields.Date.context_today(local, timestamp)


class ExpirySlot(models.Model):
    _name = 'leave.expiry.slot'
    _explanation = 'Reserves a type during an active campaign to prevent concurrent issues.'
    _description = 'Active leave expiry campaign reservation'
    _rec_name = 'campaign_id'

    campaign_id = fields.Many2one('leave.expiry.campaign', required=True, ondelete='cascade')
    company_id = fields.Many2one('res.company', required=True, index=True)
    year = fields.Integer(required=True)
    cutoff = fields.Date(required=True)
    type_id = fields.Many2one('hr.work.entry.type', required=True, ondelete='cascade')

    _active_type = models.Constraint(
        'unique(company_id, year, cutoff, type_id)', 'This leave type already has an active campaign.',
    )
