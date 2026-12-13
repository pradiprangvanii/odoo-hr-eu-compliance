# Leave expiry notices and receipts

Free Community add-on for Odoo 18.0. Install the matching release for 18.0, 19.0 or 20.0. Requires Time Off and the ReportLab library included in the supported Odoo environment. See [setup](docs/SETUP.md).

## Purpose

Run one campaign per company and leave year. Preview the employees who have leave left. Send one personal PDF by work email or record a printed handover. Review outstanding employees before the cutoff and issue one follow-up when leave remains. This module never changes allocations or decides whether leave has legally expired.

## Existing options

| Option                                                                                     | Typical use                                                             | What to check                                     |
|--------------------------------------------------------------------------------------------|-------------------------------------------------------------------------|---------------------------------------------------|
| Time Off                                                                                   | Shows remaining balances and nearest expiry                             | Check each person's figures at the issue date     |
| This module                                                                                | Personal notices, receipt events, paper handover and coverage           | Review ambiguous dates and unconfirmed delivery   |

## Review before deployment

Official sources reviewed on 12 December 2026 include [CJEU C-684/16](https://eur-lex.europa.eu/legal-content/EN/TXT/HTML/?uri=CELEX%3A62016CJ0684), [BAG 9 AZR 541/15](https://www.bundesarbeitsgericht.de/entscheidung/9-azr-541-15/), [CJEU C-120/21](https://eur-lex.europa.eu/legal-content/EN/TXT/?uri=CELEX%3A62021CJ0120) and [BAG 9 AZR 266/20](https://www.bundesarbeitsgericht.de/entscheidung/9-azr-266-20/). They address the opportunity to use paid leave, employer information and limitation. Review additional Austrian entitlements separately against [OGH 8 ObA 23/23z](https://www.ris.bka.gv.at/Dokumente/Justiz/JJR_20230627_OGH0002_008OBA00023_23Z0000_000/JJR_20230627_OGH0002_008OBA00023_23Z0000_000.html). Confirm the delivery process, timing, sickness exceptions and wording with counsel. This is not legal advice.

## Operation

The hourly scheduled action processes up to 80 employees per campaign in a batch. It uses get_allocation_data and the dashboard's virtual remaining balance, including planned deductions. The time type comes from hr.leave.type and its request unit. A different nearest expiry requires HR review. A queue entry or printout leaves the employee outstanding until dispatch or recorded handover. Receipt confirmation is independent. SMTP acceptance cannot establish inbox delivery. Check bounced mail separately.

## Recovery and review

See [Setup and recovery](docs/SETUP.md) for updated paper copies, late handover, supplements and verified bounces. Shared mailboxes use paper. A missing transport result stays unknown. An unsupported character stops the PDF for review. The live list shows ambiguous types even after the one-time HR warning.

## Privacy and retention

Each company stores names, department, employee and type references, units and balances, dates, email recipient, language-specific wording, PDF, SHA-256 digest and delivery events with actor, method and timestamps. HR officers see company records. Managers can see personal notices of direct reports. Employees can see their own. Campaigns, working lists, logs and addresses are restricted to HR.

Set the retention period in days before activation. Use the later of closure and the last evidence event, including late receipts. A hold suspends automatic deletion. Daily maintenance removes expired evidence and coverage, leaving campaign configuration. Outgoing mail and its temporary attachment are reconciled on the next active scan. A paused campaign can reconcile queue results. The transport check cancels pending letters if the campaign is paused. Manage external mailboxes, backups, printed copies and exported data under your own retention process.

No public receipt links, external HTTP calls, payroll hooks or Enterprise dependencies. Enterprise overlap was unverified on 12 December 2026. Recheck before release if read-only sources become available. Licence LGPL-3.
