# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

import frappe

import erpnext


def execute():
	companies = frappe.get_all("Company", filters={"is_group": 0}, pluck="name")
	if not companies:
		return

	default_company = erpnext.get_default_company() or companies[0]
	internal_suppliers = {company: ensure_internal_supplier(company) for company in companies}

	backfill_workstations(internal_suppliers, default_company)
	backfill_bom_operations(internal_suppliers, default_company)
	backfill_work_order_operations(internal_suppliers, default_company)
	backfill_job_cards(internal_suppliers, default_company)


def ensure_internal_supplier(company: str) -> str:
	if supplier := frappe.db.get_value(
		"Supplier", {"is_internal_supplier": 1, "represents_company": company}, "name"
	):
		ensure_allowed_company(supplier, company)
		return supplier

	abbr = frappe.get_cached_value("Company", company, "abbr") or company
	supplier_name = f"In-House Capacity - {abbr}"
	supplier = frappe.get_doc(
		{
			"doctype": "Supplier",
			"supplier_name": supplier_name,
			"supplier_type": "Company",
			"is_internal_supplier": 1,
			"represents_company": company,
			"companies": [{"company": company}],
		}
	)
	supplier.insert(ignore_permissions=True)
	return supplier.name


def ensure_allowed_company(supplier: str, company: str) -> None:
	if not frappe.db.exists(
		"Allowed To Transact With",
		{"parenttype": "Supplier", "parent": supplier, "company": company},
	):
		doc = frappe.get_doc("Supplier", supplier)
		doc.append("companies", {"company": company})
		doc.save(ignore_permissions=True)


def backfill_workstations(internal_suppliers: dict[str, str], default_company: str) -> None:
	for row in frappe.get_all(
		"Workstation", fields=["name", "warehouse", "plant_floor", "supplier"], filters={"supplier": ("is", "not set")}
	):
		company = get_workstation_company(row.warehouse, row.plant_floor) or default_company
		frappe.db.set_value(
			"Workstation", row.name, "supplier", internal_suppliers[company], update_modified=False
		)


def backfill_bom_operations(internal_suppliers: dict[str, str], default_company: str) -> None:
	for row in frappe.get_all(
		"BOM Operation",
		fields=["name", "parent", "parenttype", "workstation", "supplier"],
		filters={"supplier": ("is", "not set")},
	):
		supplier = get_workstation_supplier(row.workstation)
		if not supplier:
			company = (
				frappe.get_cached_value("BOM", row.parent, "company")
				if row.parenttype == "BOM"
				else default_company
			)
			supplier = internal_suppliers[company]

		frappe.db.set_value("BOM Operation", row.name, "supplier", supplier, update_modified=False)


def backfill_work_order_operations(internal_suppliers: dict[str, str], default_company: str) -> None:
	for row in frappe.get_all(
		"Work Order Operation",
		fields=["name", "parent", "workstation", "supplier"],
		filters={"supplier": ("is", "not set")},
	):
		supplier = get_workstation_supplier(row.workstation)
		if not supplier:
			company = frappe.get_cached_value("Work Order", row.parent, "company") or default_company
			supplier = internal_suppliers[company]

		frappe.db.set_value("Work Order Operation", row.name, "supplier", supplier, update_modified=False)


def backfill_job_cards(internal_suppliers: dict[str, str], default_company: str) -> None:
	for row in frappe.get_all(
		"Job Card",
		fields=["name", "company", "workstation", "operation_id", "supplier"],
		filters={"supplier": ("is", "not set")},
	):
		supplier = get_workstation_supplier(row.workstation)
		if not supplier and row.operation_id:
			supplier = frappe.get_cached_value("Work Order Operation", row.operation_id, "supplier")
		if not supplier:
			supplier = internal_suppliers.get(row.company or default_company)

		frappe.db.set_value("Job Card", row.name, "supplier", supplier, update_modified=False)


def get_workstation_company(warehouse: str | None, plant_floor: str | None) -> str | None:
	if plant_floor:
		return frappe.get_cached_value("Plant Floor", plant_floor, "company")
	if warehouse:
		return frappe.get_cached_value("Warehouse", warehouse, "company")
	return None


def get_workstation_supplier(workstation: str | None) -> str | None:
	if not workstation:
		return None
	return frappe.get_cached_value("Workstation", workstation, "supplier")
