# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

import frappe
from frappe import _, bold
from frappe.utils import cint

import erpnext


class CapacityProviderError(frappe.ValidationError):
	pass


def get_default_internal_supplier(company: str | None = None) -> str | None:
	company = company or erpnext.get_default_company()

	filters = {"is_internal_supplier": 1, "disabled": 0}
	if company:
		filters["represents_company"] = company

	return frappe.db.get_value("Supplier", filters, "name")


def get_workstation_supplier(workstation: str | None) -> str | None:
	if not workstation:
		return None

	return frappe.get_cached_value("Workstation", workstation, "supplier")


def is_internal_capacity_provider(supplier: str | None) -> bool:
	if not supplier:
		return False

	return bool(cint(frappe.get_cached_value("Supplier", supplier, "is_internal_supplier")))


def resolve_capacity_supplier(
	company: str | None = None,
	workstation: str | None = None,
	supplier: str | None = None,
) -> str | None:
	return supplier or get_workstation_supplier(workstation) or get_default_internal_supplier(company)


def validate_capacity_provider(workstation: str | None, supplier: str | None, row_label: str) -> None:
	if not supplier:
		frappe.throw(_("{0}: Supplier is mandatory").format(row_label), CapacityProviderError)

	if not workstation:
		return

	workstation_supplier = get_workstation_supplier(workstation)
	if workstation_supplier and workstation_supplier != supplier:
		frappe.throw(
			_(
				"{0}: Supplier {1} does not match supplier {2} configured on workstation {3}"
			).format(
				row_label,
				bold(supplier),
				bold(workstation_supplier),
				bold(workstation),
			),
			CapacityProviderError,
		)


def validate_subcontracted_supplier(supplier: str | None, is_subcontracted: int, row_label: str) -> None:
	if supplier and is_subcontracted and is_internal_capacity_provider(supplier):
		frappe.throw(
			_("{0}: Internal supplier {1} cannot be used for subcontracted manufacturing").format(
				row_label, bold(supplier)
			),
			CapacityProviderError,
		)
