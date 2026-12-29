#!/usr/bin/env python3
"""Auditoria SOLO LECTURA del plan de cuentas VE (ve_binaural) en bases existentes.

Uso en odoo shell (no realiza escrituras en BD):
    odoo shell -c /opt/odoo/auto/odoo.conf -d <bd> --no-http < \\
        l10n_ve_binaural/scripts/audit_coa_ve.py

Opcional:
    AUDIT_JSON=1   Imprime el reporte completo en formato JSON.
    COMPANY_ID=1   Restringe la auditoria a una compania especifica.
"""

import csv
import json
import os
from pathlib import Path

REMOVED_THIRD_PARTY_CODES = frozenset(
    {
        "1127001",
        "1127002",
        "1127003",
        "1127004",
        "1127005",
        "2121001",
        "2121002",
        "2121003",
        "2123001",
        "2123002",
        "2123003",
        "2123004",
        "2123005",
    }
)


def _load_reference_template(csv_path):
    """Carga el CSV canonico de l10n_ve_binaural indexado por codigo."""
    expected = {}
    with open(csv_path, encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh):
            code = row["code"].strip()
            expected[code] = {
                "xml_id": row["id"].strip(),
                "name": row["name"].strip(),
                "name_es": row.get("name@es", "").strip(),
                "account_type": row["account_type"].strip(),
                "reconcile": row["reconcile"].strip() == "True",
            }
    return expected


def _resolve_reference_csv(csv_path=None):
    """Resuelve la ruta del CSV canonico soportando import directo y stdin en odoo shell."""
    if csv_path:
        return Path(csv_path)
    if "__file__" in globals():
        return (
            Path(__file__).resolve().parent.parent
            / "data"
            / "template"
            / "account.account-ve_binaural.csv"
        )
    from odoo.tools import file_path  # pylint: disable=import-outside-toplevel

    return Path(file_path("l10n_ve_binaural/data/template/account.account-ve_binaural.csv"))


def audit_company_coa(env, company_id=None, csv_path=None):
    """Audita en modo SOLO LECTURA el plan de cuentas VE contra el CSV corregido."""
    csv_path = _resolve_reference_csv(csv_path)
    expected = _load_reference_template(csv_path)

    domain = [("id", "=", company_id)] if company_id else []
    companies = env["res.company"].sudo().search(domain)
    report = {
        "database": env.cr.dbname,
        "reference_csv": str(csv_path),
        "reference_account_count": len(expected),
        "companies": [],
    }

    Account = env["account.account"].sudo().with_context(active_test=False)
    MoveLine = env["account.move.line"].sudo()
    IrDefault = env["ir.default"].sudo()

    for company in companies:
        accounts = Account.search([("company_ids", "in", company.ids)])
        by_code = {acc.with_company(company).code: acc for acc in accounts}

        type_mismatches = []
        reconcile_mismatches = []
        missing_codes = []

        for code, ref in sorted(expected.items()):
            acc = by_code.get(code)
            if not acc:
                missing_codes.append(
                    {
                        "code": code,
                        "expected_type": ref["account_type"],
                        "expected_reconcile": ref["reconcile"],
                        "name_es": ref["name_es"] or ref["name"],
                    }
                )
                continue
            if acc.account_type != ref["account_type"]:
                type_mismatches.append(
                    {
                        "code": code,
                        "name": acc.name,
                        "actual_type": acc.account_type,
                        "expected_type": ref["account_type"],
                        "move_line_count": MoveLine.search_count(
                            [("company_id", "=", company.id), ("account_id", "=", acc.id)]
                        ),
                    }
                )
            if bool(acc.reconcile) != ref["reconcile"]:
                reconcile_mismatches.append(
                    {
                        "code": code,
                        "name": acc.name,
                        "actual_reconcile": bool(acc.reconcile),
                        "expected_reconcile": ref["reconcile"],
                        "move_line_count": MoveLine.search_count(
                            [("company_id", "=", company.id), ("account_id", "=", acc.id)]
                        ),
                    }
                )

        third_party_present = []
        for code in sorted(REMOVED_THIRD_PARTY_CODES):
            acc = by_code.get(code)
            if acc:
                third_party_present.append(
                    {
                        "code": code,
                        "name": acc.name,
                        "active": bool(acc.active),
                        "move_line_count": MoveLine.search_count(
                            [("company_id", "=", company.id), ("account_id", "=", acc.id)]
                        ),
                    }
                )

        def _account_summary(acc_id):
            if not acc_id:
                return None
            acc = Account.browse(acc_id).exists()
            if not acc:
                return None
            return f"{acc.with_company(company).code} {acc.name}"

        default_income_id = IrDefault._get(
            "product.category",
            "property_account_income_categ_id",
            company_id=company.id,
        )
        default_expense_id = IrDefault._get(
            "product.category",
            "property_account_expense_categ_id",
            company_id=company.id,
        )

        report["companies"].append(
            {
                "id": company.id,
                "name": company.name,
                "chart_template": company.chart_template or "",
                "account_count": len(accounts),
                "defaults": {
                    "company_income_account": _account_summary(company.income_account_id.id),
                    "company_expense_account": _account_summary(company.expense_account_id.id),
                    "company_transfer_account": _account_summary(company.transfer_account_id.id),
                    "categ_default_income": _account_summary(default_income_id),
                    "categ_default_expense": _account_summary(default_expense_id),
                },
                "summary": {
                    "type_mismatches": len(type_mismatches),
                    "reconcile_mismatches": len(reconcile_mismatches),
                    "missing_codes": len(missing_codes),
                    "third_party_present": len(third_party_present),
                },
                "type_mismatches": type_mismatches,
                "reconcile_mismatches": reconcile_mismatches,
                "missing_codes": missing_codes,
                "third_party_present": third_party_present,
            }
        )

    return report


def format_report(report):
    """Formatea el resultado de auditoria en texto legible."""
    lines = [
        f"=== Auditoria SOLO LECTURA COA VE (BD: {report['database']}) ===",
        f"CSV referencia: {report['reference_csv']} ({report['reference_account_count']} cuentas)",
    ]
    for comp in report["companies"]:
        s = comp["summary"]
        lines.append("")
        lines.append(
            f"Compania [{comp['id']}] {comp['name']} | "
            f"chart_template={comp['chart_template']} | cuentas={comp['account_count']}"
        )
        d = comp["defaults"]
        lines.append(
            "  Defaults: "
            f"income={d['company_income_account']} | "
            f"expense={d['company_expense_account']} | "
            f"transfer={d['company_transfer_account']}"
        )
        lines.append(
            "  ir.default product.category: "
            f"income={d['categ_default_income']} | "
            f"expense={d['categ_default_expense']}"
        )
        lines.append(
            f"  Diferencias: account_type={s['type_mismatches']}, "
            f"reconcile={s['reconcile_mismatches']}, "
            f"faltantes={s['missing_codes']}, "
            f"terceros_ajenos={s['third_party_present']}"
        )
        for item in comp["type_mismatches"]:
            lines.append(
                f"    [TYPE] {item['code']} ({item['name']}): "
                f"{item['actual_type']} != {item['expected_type']} "
                f"(apuntes={item['move_line_count']})"
            )
        for item in comp["reconcile_mismatches"]:
            lines.append(
                f"    [RECONCILE] {item['code']} ({item['name']}): "
                f"{item['actual_reconcile']} != {item['expected_reconcile']} "
                f"(apuntes={item['move_line_count']})"
            )
        for item in comp["missing_codes"]:
            lines.append(
                f"    [MISSING] {item['code']} ({item['name_es']}): "
                f"esperado {item['expected_type']} reconcile={item['expected_reconcile']}"
            )
        for item in comp["third_party_present"]:
            lines.append(
                f"    [THIRD_PARTY] {item['code']} ({item['name']}): "
                f"active={item['active']} apuntes={item['move_line_count']}"
            )
    return "\n".join(lines)


if "env" in globals():
    _company_env = os.environ.get("COMPANY_ID")
    _company_id = int(_company_env) if _company_env else None
    _csv_env = os.environ.get("AUDIT_CSV_PATH")
    _result = audit_company_coa(env, company_id=_company_id, csv_path=_csv_env)  # noqa: F821
    if os.environ.get("AUDIT_JSON") == "1":
        print(json.dumps(_result, ensure_ascii=False, indent=2))
    else:
        print(format_report(_result))
