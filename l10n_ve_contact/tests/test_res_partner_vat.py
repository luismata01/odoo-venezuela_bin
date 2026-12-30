from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, tagged


@tagged("res_partner", "bin", "-at_install", "post_install")
class TestResPartnerVat(TransactionCase):
    def setUp(self):
        super().setUp()
        self.country_ve = self.env.ref("base.ve")
        self.company = self.env.ref("base.main_company")
        self.company.write({
            "validate_user_creation_by_company": True,
            "validate_user_creation_general": False,
        })

    def _create_partner(self, **vals):
        defaults = {
            "country_id": self.country_ve.id,
        }
        defaults.update(vals)
        return self.env["res.partner"].create(defaults)

    def test_child_contact_shares_parent_vat_on_create(self):
        parent = self._create_partner(
            name="INVERSIONES GS6 CORP, C.A.",
            is_company=True,
            prefix_vat="J",
            vat="508509579",
        )
        child = self._create_partner(
            name="Bachar",
            parent_id=parent.id,
            prefix_vat="J",
            vat="508509579",
        )
        self.assertEqual(child.commercial_partner_id, parent)
        self.assertEqual(child.prefix_vat, "J")
        self.assertEqual(child.vat, "508509579")

    def test_child_contact_created_without_vat_syncs_from_parent(self):
        parent = self._create_partner(
            name="INVERSIONES GS6 CORP, C.A.",
            is_company=True,
            prefix_vat="J",
            vat="508509579",
        )
        # An unrelated person with prefix V and same digits must not collide.
        self._create_partner(
            name="Persona V",
            is_company=False,
            prefix_vat="V",
            vat="508509579",
        )
        child = self._create_partner(
            name="Bachar",
            parent_id=parent.id,
        )
        self.assertEqual(child.commercial_partner_id, parent)
        self.assertEqual(child.prefix_vat, "J")
        self.assertEqual(child.vat, "508509579")

    def test_parent_vat_write_syncs_to_existing_child_and_is_idempotent(self):
        parent = self._create_partner(
            name="INVERSIONES GS6 CORP, C.A.",
            is_company=True,
            prefix_vat="J",
        )
        child = self._create_partner(
            name="Bachar",
            parent_id=parent.id,
        )
        self.assertEqual(child.prefix_vat, "J")
        parent.write({"vat": "508509579"})
        parent.write({"vat": "508509579"})
        self.assertEqual(child.prefix_vat, "J")
        self.assertEqual(child.vat, "508509579")

    def test_second_independent_company_with_same_vat_raises(self):
        self._create_partner(
            name="INVERSIONES GS6 CORP, C.A.",
            is_company=True,
            prefix_vat="J",
            vat="508509579",
        )
        with self.assertRaises(ValidationError):
            self._create_partner(
                name="Otra Empresa, C.A.",
                is_company=True,
                prefix_vat="J",
                vat="508509579",
            )

    def test_two_independent_natural_persons_with_same_vat_raises(self):
        self._create_partner(
            name="Persona Uno",
            is_company=False,
            prefix_vat="V",
            vat="27436422",
        )
        with self.assertRaises(ValidationError):
            self._create_partner(
                name="Persona Dos",
                is_company=False,
                prefix_vat="V",
                vat="27436422",
            )

    def test_sub_company_with_same_vat_raises(self):
        parent = self._create_partner(
            name="INVERSIONES GS6 CORP, C.A.",
            is_company=True,
            prefix_vat="J",
            vat="508509579",
        )
        with self.assertRaises(ValidationError):
            self._create_partner(
                name="Sucursal Independiente, C.A.",
                parent_id=parent.id,
                is_company=True,
                prefix_vat="J",
                vat="508509579",
            )

    def test_detaching_child_with_parent_vat_raises(self):
        parent = self._create_partner(
            name="INVERSIONES GS6 CORP, C.A.",
            is_company=True,
            prefix_vat="J",
            vat="508509579",
        )
        child = self._create_partner(
            name="Bachar",
            parent_id=parent.id,
        )
        with self.assertRaises(ValidationError):
            child.write({"parent_id": False})

    def test_promoting_child_to_company_with_parent_vat_raises(self):
        parent = self._create_partner(
            name="INVERSIONES GS6 CORP, C.A.",
            is_company=True,
            prefix_vat="J",
            vat="508509579",
        )
        child = self._create_partner(
            name="Bachar",
            parent_id=parent.id,
        )
        with self.assertRaises(ValidationError):
            child.write({"is_company": True})

    def test_create_without_explicit_prefix_uses_default_v_and_blocks_dup(self):
        self._create_partner(
            name="Persona Default Uno",
            vat="19876543",
        )
        with self.assertRaises(ValidationError):
            self._create_partner(
                name="Persona Default Dos",
                vat="19876543",
            )

    def test_empty_vat_and_different_prefix_allowed(self):
        self._create_partner(name="Sin RIF Uno", vat=False)
        self._create_partner(name="Sin RIF Dos", vat=False)
        self._create_partner(name="Empresa J", is_company=True, prefix_vat="J", vat="508509579")
        self._create_partner(name="Persona V", is_company=False, prefix_vat="V", vat="508509579")

    def test_multi_company_validation_by_company(self):
        other_company = self.env["res.company"].create({"name": "Compania Secundaria"})
        self._create_partner(
            name="GS6 C1",
            is_company=True,
            prefix_vat="J",
            vat="508509579",
            company_id=self.company.id,
        )
        # Same RIF in another company is allowed when validation is per company.
        self._create_partner(
            name="GS6 C2",
            is_company=True,
            prefix_vat="J",
            vat="508509579",
            company_id=other_company.id,
        )
        # Duplicate in the same second company is blocked even from company 1 env.
        with self.assertRaises(ValidationError):
            self._create_partner(
                name="GS6 C2 Dup",
                is_company=True,
                prefix_vat="J",
                vat="508509579",
                company_id=other_company.id,
            )

    def test_general_validation_without_company_filter(self):
        other_company = self.env["res.company"].create({"name": "Compania Global"})
        self.company.write({
            "validate_user_creation_by_company": False,
            "validate_user_creation_general": True,
        })
        self._create_partner(
            name="GS6 Global C1",
            is_company=True,
            prefix_vat="J",
            vat="508509579",
            company_id=self.company.id,
        )
        with self.assertRaises(ValidationError):
            self._create_partner(
                name="GS6 Global C2",
                is_company=True,
                prefix_vat="J",
                vat="508509579",
                company_id=other_company.id,
            )
