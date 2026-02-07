# -*- coding: utf-8 -*-
from openerp import api, fields, models, _
from openerp.exceptions import Warning

class PaySelectedSupplierInvoicesLine(models.TransientModel):
    _name = 'pay.selected.supplier.invoices.line'
    _description = 'Pay Selected Supplier Invoices Line'

    wizard_id = fields.Many2one('pay.selected.supplier.invoices.wizard', required=True, ondelete='cascade')
    invoice_id = fields.Many2one('account.invoice', string='Invoice', required=True)
    date_invoice = fields.Date(related='invoice_id.date_invoice', string='Invoice Date', readonly=True)
    number = fields.Char(related='invoice_id.number', string='Number', readonly=True)
    residual = fields.Float(string='Residual', readonly=True)
    currency_id = fields.Many2one('res.currency', string='Currency', readonly=True)

    select = fields.Boolean(string='Pay', default=True)
    amount = fields.Float(string='Pay Amount')  # can be partial


class PaySelectedSupplierInvoicesWizard(models.TransientModel):
    _name = 'pay.selected.supplier.invoices.wizard'
    _description = 'Pay Selected Supplier Invoices Wizard'

    partner_id = fields.Many2one('res.partner', string='Supplier', required=True)
    journal_id = fields.Many2one('account.journal', string='Payment Journal', required=True,
                                 domain=[('type', 'in', ['bank', 'cash'])])
    date = fields.Date(string='Payment Date', default=fields.Date.context_today, required=True)
    reference = fields.Char(string='Payment Reference')
    cheque_number = fields.Char('Cheque Number', required=True)
    cheque_issue_date= fields.Date('Issue Date',required=True)
    cheque_disburse_date = fields.Date('Disburse Date',required=True)

    currency_id = fields.Many2one('res.currency', string='Currency', readonly=True)
    company_id = fields.Many2one('res.company', string='Company', default=lambda self: self.env.user.company_id.id)

    line_ids = fields.One2many('pay.selected.supplier.invoices.line', 'wizard_id', string='Invoices')

    @api.onchange('partner_id')
    def _onchange_partner_id(self):
        """Load all open supplier invoices for this partner."""
        self.line_ids = [(5, 0, 0)]
        self.currency_id = False

        if not self.partner_id:
            return

        inv_obj = self.env['account.invoice']
        invoices = inv_obj.search([
            ('partner_id', '=', self.partner_id.id),
            ('type', 'in', ['in_invoice', 'in_refund']),
            ('state', '=', 'open'),
        ], order='date_invoice asc, id asc')

        # If you want to block mixing different currencies, enforce it:
        currencies = set([inv.currency_id.id for inv in invoices if inv.currency_id])
        if len(currencies) > 1:
            raise Warning(_("Selected supplier has open invoices in multiple currencies. "
                            "Please pay per currency separately."))

        self.currency_id = invoices[:1].currency_id.id if invoices else False

        lines = []
        for inv in invoices:
            lines.append((0, 0, {
                'invoice_id': inv.id,
                'residual': inv.residual,
                'currency_id': inv.currency_id.id,
                'select': True,
                'amount': inv.residual,  # default full pay
            }))
        self.line_ids = lines

    def _get_invoice_payable_move_line(self, invoice):
        """Return the payable move line of an invoice (unreconciled)."""
        invoice.ensure_one()
        if not invoice.move_id:
            raise Warning(_("Invoice %s has no journal entry yet.") % (invoice.number or invoice.id))

        payable_lines = invoice.move_id.line_id.filtered(
            lambda l: l.account_id.type == 'payable'
                      and l.partner_id.id == invoice.partner_id.id
                      and not l.reconcile_id
        )

        if not payable_lines:
            raise Warning(_("No open payable move line found for invoice %s.") % (invoice.number or invoice.id))

        # Usually exactly one payable line
        return payable_lines[0]

    @api.multi
    def action_create_payment(self):
        self.ensure_one()

        selected_lines = [l for l in self.line_ids if l.select and l.amount and l.amount > 0.0]
        if not selected_lines:
            raise Warning(_("Please select at least one invoice and set a positive pay amount."))

        # Validate amounts
        for l in selected_lines:
            if l.amount > l.residual + 0.00001:
                raise Warning(_("Pay amount cannot exceed residual for invoice %s.") % (l.invoice_id.number or l.invoice_id.id))

        total_amount = sum(l.amount for l in selected_lines)

        # Create ONE voucher (=> ONE journal entry)
        voucher_obj = self.env['account.voucher']
        voucher_line_obj = self.env['account.voucher.line']

        # Determine payment account (journal default debit/credit)
        # For payment voucher, Odoo uses journal's default account.
        if not (self.journal_id.default_credit_account_id or self.journal_id.default_debit_account_id):
            raise Warning(_("Please configure default accounts on the payment journal."))

        # In Odoo 8, supplier payment voucher typically uses payable account as "account_id"
        # Use partner's payable account:
        # Supplier payment = money OUT -> credit the Bank/Cash account
        liquidity_account = self.journal_id.default_credit_account_id
        if not liquidity_account:
            raise Warning(_("Please set Default Credit Account on the payment journal."))

        # We'll still reconcile payable via voucher lines (invoice payable move lines)
        voucher_vals = {
            'partner_id': self.partner_id.id,
            'journal_id': self.journal_id.id,
            'company_id': self.company_id.id,
            'date': self.date,
            'reference': self.reference or '',
            'type': 'payment',
            'account_id': liquidity_account.id,   # ✅ THIS is the key change
            'amount': total_amount,
            'currency_id': self.currency_id.id if self.currency_id else self.company_id.currency_id.id,
            'name': self.reference or _('Supplier Payment'),
            'cheque_number': self.cheque_number,
            'cheque_issue_date': self.cheque_issue_date,
            'cheque_disburse_date': self.cheque_disburse_date,
        }
        voucher = voucher_obj.create(voucher_vals)


        # Create voucher lines to reconcile each invoice payable move line.
        # For supplier invoices, payable line is CREDIT; we create a DEBIT voucher line (type='dr').
        for wiz_line in selected_lines:
            inv = wiz_line.invoice_id
            move_line = self._get_invoice_payable_move_line(inv)

            voucher_line_obj.create({
                'voucher_id': voucher.id,
                'name': inv.number or inv.name or '/',
                'move_line_id': move_line.id,
                'account_id': move_line.account_id.id,
                'type': 'dr',                 # debit to reconcile credit payable
                'amount': wiz_line.amount,    # supports partial payment
                'reconcile': True,
            })

        # Post voucher => creates ONE journal entry and does reconciliation
        voucher.proforma_voucher()

        # Return voucher form vie
        return {
    'type': 'ir.actions.act_window',
    'name': 'Payment Voucher',
    'res_model': 'account.voucher',
    'res_id': voucher.id,
    'view_type': 'form',
    'view_mode': 'form',
    'target': 'current',
}

