# Copyright 2026 Pradip Rangvani
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0.html).

{
    'name': 'Leave Expiry Notices and Receipts',

    'summary': 'Track upcoming leave expiry, personal notices and outstanding receipts',

    'author': 'Pradip Rangvani',
    'website': 'https://pradiprangvani.cv',
    'category': 'Human Resources/Time Off',
    'version': '19.0.1.0.0',
    'license': 'LGPL-3',

    'depends': [
        'hr_holidays',
    ],

    'data': [
        'security/ir.model.access.csv',
        'security/rules.xml',
        'data/cron.xml',
        'views/notice.xml',
    ],

    'demo': [
        'demo/campaign.xml',
    ],

    'images': ['static/description/banner.png'],
}
