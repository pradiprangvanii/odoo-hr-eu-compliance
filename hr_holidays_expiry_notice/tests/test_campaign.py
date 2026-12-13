# Copyright 2026 Pradip Rangvani
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0.html).

from ast import literal_eval
from datetime import date, timedelta
from pathlib import Path

from freezegun import freeze_time

from odoo import fields
from odoo.tests import tagged

from .common import NoticeCase


@tagged('post_install', '-at_install')
class TestCampaign(NoticeCase):

    def test_ln_01_ln_02_ln_05_ln_06_preview_and_warning(self):
        self.campaign.action_preview()
        self.assertFalse(self.campaign.notice_ids)
        figures = self.kind.get_allocation_data(self.employee, self.today)[self.employee][0][1]
        self.assertEqual(self.campaign.coverage_ids.remaining, figures['virtual_remaining_leaves'])
        self.assertEqual(self.campaign.coverage_ids.risk, 7)
        joiner = self.env['hr.employee'].create({'name': 'New Example', 'date_version': self.today - timedelta(days=2)})
        self.allocate(joiner, 3)
        self.issue()
        self.issue()
        self.assertEqual(len(self.campaign.activity_ids), 1)
        self.assertEqual(self.campaign.coverage_ids.employee_id, self.employee | joiner)
        self.assertEqual(len(self.campaign.notice_ids), 2)
        self.env['hr.employee.departure'].create({
            'employee_id': joiner.id, 'dismissal_date': self.today,
        })
        self.assertTrue(joiner.active)
        self.assertEqual(joiner.departure_date, self.today)
        self.campaign.action_preview()
        self.assertNotIn(joiner, self.campaign.coverage_ids.employee_id)

    def test_ln_02_earlier_expiry(self):
        self.allocate(self.employee, 2, self.today + timedelta(days=10))
        self.assertFalse(self.issue())
        self.assertEqual(self.campaign.coverage_ids.status, 'review')

    def test_nfr_05_disabled(self):
        self.campaign.with_user(self.manager).action_pause()
        self.env.flush_all()
        self.kind.get_allocation_data(self.employee, self.today)
        start = self.env.cr.sql_log_count
        self.kind.get_allocation_data(self.employee, self.today)
        queries = self.env.cr.sql_log_count - start
        with self.assertQueryCount(queries):
            self.kind.get_allocation_data(self.employee, self.today)
        self.env['leave.expiry.campaign']._cron_scan()
        self.assertFalse(self.campaign.notice_ids)

    def test_ln_02_hours_and_days(self):
        kind = self.env['hr.work.entry.type'].create({
            'name': 'Notice hours', 'request_unit': 'hour', 'requires_allocation': True,
            'code': 'LNHR', 'count_as': 'absence', 'unit_of_measure': 'hour',
            'allocation_validation_type': 'no_validation',
        })
        self.allocate(self.employee, 2, kind=kind)
        data = self.campaign._allocation_data(self.employee, self.today, kind | self.kind)[self.employee]
        amounts = {row['unit']: row for row in self.campaign._figures(data)}
        self.assertEqual(amounts['day']['risk'], 7)
        self.assertEqual(amounts['hour']['risk'], amounts['hour']['remaining'])
        self.assertGreater(amounts['hour']['remaining'], 2)

    def test_nfr_01_nfr_04_nfr_12_nfr_13_install(self):
        root = Path(__file__).resolve().parents[1]
        manifest = literal_eval((root / '__manifest__.py').read_text())
        self.assertEqual(manifest['depends'], ['hr_holidays'])
        self.assertFalse((root / 'controllers').exists())

    @freeze_time('2024-01-01')
    def test_ln_02_limited_carryover(self):
        employee = self.env['hr.employee'].create({'name': 'Riley Example'})
        level = {
            'start_type': 'day', 'frequency': 'yearly', 'yearly_day': 1,
            'added_value': 10, 'added_value_type': 'day', 'cap_accrued_time': False,
            'milestone_date': 'creation', 'yearly_month': '1',
            'action_with_unused_accruals': 'all', 'carryover_options': 'limited',
            'max_carriedover_duration': 5,
        }
        plan = self.env['hr.leave.accrual.plan'].create({
            'name': 'Limited annual carry', 'carryover_date': 'year_start',
            'can_be_carryover': True, 'work_entry_type_id': self.kind.id,
            'level_ids': [fields.Command.create(level)],
        })
        self.env['hr.leave.allocation'].create({
            'date_from': date(2024, 1, 1), 'accrual_plan_id': plan.id, 'number_of_days': 0,
            'employee_id': employee.id, 'work_entry_type_id': self.kind.id,
        })
        campaign = self.campaign.copy({'send_on': date(2025, 1, 1), 'cutoff': date(2026, 1, 1)})
        data = campaign._allocation_data(employee, campaign.send_on)[employee]
        line = campaign._figures(data)[0]
        self.assertEqual(line['risk'], 5)
        self.assertEqual(line['status'], 'due')
