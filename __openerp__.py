# -*- coding: utf-8 -*-
{
    'name': 'Pay Selected Supplier Invoices (Single Payment)',
    'version': '8.0.1.0.0',
    'category': 'Accounting',
    'depends': ['account'],
    'data': [
        'views/pay_selected_invoices_view.xml',
        'report/report.xml',
        'report/report_payment_voucher.xml',
        'views/account_voucher_print_button.xml',
        'views/account_invoice_action.xml',
        'views/account_voucher_view.xml',
        
    ],
    'installable': True,
}
