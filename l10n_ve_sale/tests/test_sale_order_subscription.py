from dateutil.relativedelta import relativedelta

from odoo import Command, fields
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "l10n_ve_sale", "l10n_ve_sale_subscription")
class TestSaleOrderSubscriptionInvoicing(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.tax_zero = cls.env["account.tax"].create(
            {
                "name": "Exento 0% Test VE",
                "type_tax_use": "sale",
                "amount_type": "percent",
                "amount": 0.0,
                "country_id": cls.company.account_fiscal_country_id.id,
            }
        )
        cls.partner = cls.env["res.partner"].create(
            {
                "name": "Cliente Suscripcion VE",
                "country_id": cls.company.account_fiscal_country_id.id,
            }
        )
        cls.product_regular = cls.env["product.product"].create(
            {
                "name": "Servicio Estandar VE",
                "type": "service",
                "invoice_policy": "order",
                "list_price": 10.0,
                "taxes_id": [Command.set([cls.tax_zero.id])],
            }
        )

    def test_regular_order_splits_by_max_product_invoice(self):
        """Regular orders exceeding max_product_invoice split into multiple invoices."""
        self.company.max_product_invoice = 2
        order = self.env["sale.order"].create(
            {
                "partner_id": self.partner.id,
                "order_line": [
                    Command.create(
                        {
                            "product_id": self.product_regular.id,
                            "name": f"Linea {idx}",
                            "product_uom_qty": 1.0,
                            "price_unit": 10.0,
                            "tax_ids": [Command.set([self.tax_zero.id])],
                        }
                    )
                    for idx in range(5)
                ],
            }
        )
        order.action_confirm()

        invoices = order._create_invoices(final=True)

        self.assertEqual(len(invoices), 3)
        self.assertEqual(
            sorted(len(inv.invoice_line_ids) for inv in invoices),
            [1, 2, 2],
        )

    def test_subscription_create_invoices_and_recurring_renewal(self):
        """Subscription invoicing delegates once without draft-invoice loop errors."""
        if "is_subscription" not in self.env["sale.order"]._fields:
            self.skipTest("sale_subscription is not installed")

        plan = self.env["sale.subscription.plan"].create(
            {
                "name": "Mensual Test VE",
                "billing_period_value": 1,
                "billing_period_unit": "month",
            }
        )
        product_sub = self.env["product.product"].create(
            {
                "name": "Alojamiento Mensual Test",
                "type": "service",
                "invoice_policy": "order",
                "recurring_invoice": True,
                "list_price": 50.0,
                "taxes_id": [Command.set([self.tax_zero.id])],
            }
        )
        start_date = fields.Date.today() - relativedelta(months=1)
        subscription = self.env["sale.order"].create(
            {
                "partner_id": self.partner.id,
                "plan_id": plan.id,
                "start_date": start_date,
                "next_invoice_date": start_date,
                "order_line": [
                    Command.create(
                        {
                            "product_id": product_sub.id,
                            "product_uom_qty": 1.0,
                            "price_unit": 50.0,
                            "tax_ids": [Command.set([self.tax_zero.id])],
                        }
                    )
                ],
            }
        )
        subscription.action_confirm()
        subscription.next_invoice_date = start_date

        # Manual invoice creation on a subscription must not trigger the
        # sale_subscription draft-invoice ValidationError.
        draft_invoices = subscription._create_invoices(final=True)
        self.assertEqual(len(draft_invoices), 1)
        self.assertEqual(draft_invoices.state, "draft")
        draft_invoices.with_context(move_action_post_alert=True).action_post()
        self.assertEqual(draft_invoices.state, "posted")

        # Simulate recurring cron invoice generation for the next due period
        # without move_action_post_alert in context (real cron behavior).
        due_date = fields.Date.today()
        subscription.next_invoice_date = due_date
        created_moves = subscription._create_recurring_invoice().filtered(
            lambda m: m.invoice_origin == subscription.name
        )

        self.assertEqual(len(created_moves), 1)
        self.assertEqual(created_moves.state, "posted")
        self.assertFalse(subscription.payment_exception)
        self.assertEqual(
            subscription.next_invoice_date,
            due_date + relativedelta(months=1),
        )
