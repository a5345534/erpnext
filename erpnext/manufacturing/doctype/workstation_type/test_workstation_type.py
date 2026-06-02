# Copyright (c) 2022, Frappe Technologies Pvt. Ltd. and Contributors
# See license.txt

import frappe

from erpnext.manufacturing.doctype.workstation.test_workstation import make_workstation
from erpnext.manufacturing.doctype.workstation_type.workstation_type import get_workstations
from erpnext.tests.utils import ERPNextTestSuite


class TestWorkstationType(ERPNextTestSuite):
	def test_get_workstations_filters_by_supplier(self):
		workstation_type = create_workstation_type(workstation_type="Supplier Filter Type").name
		supplier_a = make_supplier("_Test Capacity Supplier A")
		supplier_b = make_supplier("_Test Capacity Supplier B")

		workstation_a = make_workstation(
			workstation_name="_Test Supplier A Workstation",
			workstation_type=workstation_type,
			supplier=supplier_a,
		).name
		make_workstation(
			workstation_name="_Test Supplier B Workstation",
			workstation_type=workstation_type,
			supplier=supplier_b,
		)

		self.assertEqual(get_workstations(workstation_type, supplier_a), [workstation_a])


def create_workstation_type(**args):
	args = frappe._dict(args)

	if workstation_type := frappe.db.exists("Workstation Type", args.workstation_type):
		return frappe.get_doc("Workstation Type", workstation_type)
	else:
		doc = frappe.new_doc("Workstation Type")
		doc.update(args)
		doc.insert()
		return doc


def make_supplier(supplier_name):
	if supplier := frappe.db.exists("Supplier", supplier_name):
		return supplier

	doc = frappe.get_doc(
		{
			"doctype": "Supplier",
			"supplier_name": supplier_name,
			"supplier_type": "Company",
			"supplier_group": "_Test Supplier Group",
		}
	)
	doc.insert()
	return doc.name
