import logging
import re
from odoo import models, fields, api, _
from odoo.exceptions import MissingError, ValidationError
from odoo.addons.l10n_ve_tools.tools import binaural_cne_query

_logger = logging.getLogger(__name__)


class ResPartner(models.Model):
    _inherit = "res.partner"

    name = fields.Char(tracking=True)

    mobile = fields.Char(tracking=True)

    property_supplier_payment_term_id = fields.Many2one(tracking=True)

    property_payment_term_id = fields.Many2one(tracking=True)

    property_product_pricelist = fields.Many2one(tracking=True)

    property_account_position_id = fields.Many2one(tracking=True)

    street = fields.Char(tracking=True)

    street2 = fields.Char(tracking=True)

    country_id = fields.Many2one(tracking=True, default= lambda self: self.env.ref("base.ve"))

    state_id = fields.Many2one(tracking=True)

    city_id = fields.Many2one(tracking=True)

    municipality = fields.Many2one(tracking=True)

    parish_id = fields.Many2one(tracking=True)

    zip = fields.Char(tracking=True)

    def _default_company_id(self):
        company_id = self.env.company.id
        return company_id

    prefix_vat = fields.Selection(
        [
            ("V", "V"),
            ("E", "E"),
            ("J", "J"),
            ("G", "G"),
            ("P", "P"),
            ("C", "C"),
        ],
        string="Prefix VAT",
        default="V",
        help="Prefix of the VAT number",
        tracking=True,
    )

    @api.model
    def _synced_commercial_fields(self):
        # Keep prefix_vat synchronized with vat across the same commercial entity.
        return super()._synced_commercial_fields() + ["prefix_vat"]

    def check_duplicate_vat(self, prefix_vat, vat, company_id=None):
        if not (prefix_vat and vat):
            return

        domain = [
            ("prefix_vat", "=", prefix_vat),
            ("vat", "=", vat),
        ]
        if self:
            self.ensure_one()
            domain.append(("id", "!=", self.id))
            if self.commercial_partner_id:
                domain.append(("commercial_partner_id", "!=", self.commercial_partner_id.id))

        if self.env.company.validate_user_creation_by_company:
            domain.append(
                ("company_id", "=", company_id or self.env.company.id)
            )
            error_message = _(
                "There is already a partner with the same VAT number for this company."
            )
        elif self.env.company.validate_user_creation_general:
            error_message = _(
                "A partner with the same VAT number already exists for this company."
            )
        else:
            error_message = _(
                "There is already a partner with the same VAT number for this company."
            )
        existing_partner = self.env["res.partner"].search(domain, limit=1)
        if existing_partner:
            raise ValidationError(error_message)

    def check_duplicate_email(self, email, company_id=None):
        if email:
            domain = [
                ("email", "=", email),
                ("id", "!=", self.id if self else False),
            ]

            if self.env.company.validate_user_creation_by_company:
                domain.extend(
                    [
                        ("company_id", "=", company_id or self.env.company.id),
                    ]
                )
                error_message = _(
                    "A partner with the same email address already exists for this company."
                )
            elif self.env.company.validate_user_creation_general:
                error_message = _(
                    "A partner with the same email already exists.")
            else:
                error_message = _(
                    "A partner with the same email address already exists for this company."
                )

            existing_partner = self.env["res.partner"].search(domain, limit=1)
            if existing_partner:
                raise ValidationError(error_message)

    company_id = fields.Many2one(
        default=_default_company_id,
    )

    @api.model_create_multi
    def create(self, vals_list):
        """This function assign the name of the person by the vat number and the prefix of the vat number
        calling the function get_default_name_by_vat from binaural_cne_query before create the partner

        Args:
            prefix_vat (string): prefix of the vat number (V)
            vat (string): vat number of the person, this number is unique in Venezuela

        Raises:
            UserError: Error to connect with CNE, please check your internet connection or try again later

        """
        for vals in vals_list:
            if vals.get("vat") and not vals.get("name", False):
                prefix_vat = vals.get("prefix_vat") or "V"
                name = vals.get("name")
                vat = vals.get("vat")
                if prefix_vat in ["V", "E"] and not name:
                    name, flag = binaural_cne_query.get_default_name_by_vat(
                        self, prefix_vat, vat
                    )
                    if flag and name:
                        vals["name"] = name
            if "email" in vals:
                self.check_duplicate_email(vals.get("email"))
        partners = super().create(vals_list)
        # Validate after super().create so defaults, parent_id and
        # commercial_partner_id are already computed for every new partner.
        for partner in partners:
            partner.check_duplicate_vat(
                partner.prefix_vat,
                partner.vat,
                company_id=partner.company_id.id or None,
            )
        return partners

    def write(self, vals):
        res = super().write(vals)
        if "prefix_vat" in vals or "vat" in vals or "parent_id" in vals or "is_company" in vals:
            for record in self:
                record.check_duplicate_vat(
                    record.prefix_vat,
                    record.vat,
                    company_id=record.company_id.id or None,
                )
        if "email" in vals:
            for record in self:
                record.check_duplicate_email(record.email)
        return res

    def _check_vat(self):
        pattern = "^[0-9]*$"
        for record in self:
            if record.vat and record.country_id.code == 'VE':
                if not re.match(pattern, record.vat):
                    raise ValidationError(_("The vat field only accepts numbers"))
        return super()._check_vat()

    @api.onchange("vat", "prefix_vat")
    def _onchange_(self):
        """This function assign the name of the person by the vat number and the prefix of the vat number
        calling the function get_default_name_by_vat from binaural_cne_query
    
        Args:
            prefix_vat (string): prefix of the vat number (V)
            vat (string): vat number of the person, this number is unique in Venezuela
        """
        if self.vat and not self.name and self.prefix_vat in ["V", "E"]:
            self._check_vat()
            name, flag = binaural_cne_query.get_default_name_by_vat(self, self.prefix_vat, self.vat)
            if not flag:
                return
            for record in self:
                record.name = name
    