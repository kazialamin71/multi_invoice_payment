# -*- coding: utf-8 -*-
from openerp import api, models, _
from openerp.exceptions import Warning as UserError

class AccountInvoice(models.Model):
    _inherit = "account.invoice"

    @api.multi
    def action_force_paid_db_only(self):
        blocked = self.filtered(lambda inv: inv.state in ('draft', 'cancel'))
        if blocked:
            raise UserError(_(
                "You can't force paid for Draft/Cancelled invoices.\n"
                "Please select only Open invoices."
            ))

        to_update = self.filtered(lambda inv: inv.state != 'paid')
        if to_update:
            to_update.write({'state': 'paid'})
        return True
