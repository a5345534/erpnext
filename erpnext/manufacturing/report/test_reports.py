import unittest

import frappe
from frappe.utils import add_days, flt, getdate, nowdate

from erpnext.tests.utils import ERPNextTestSuite, ReportFilters, ReportName, execute_script_report


class TestManufacturingReports(ERPNextTestSuite):
	def setUp(self):
		self.setup_default_filters()

	def setup_default_filters(self):
		self.last_bom = frappe.get_last_doc("BOM").name
		self.DEFAULT_FILTERS = {
			"company": "_Test Company",
			"from_date": "2010-01-01",
			"to_date": "2030-01-01",
			"warehouse": "_Test Warehouse - _TC",
		}

		self.REPORT_FILTER_TEST_CASES: list[tuple[ReportName, ReportFilters]] = [
			("BOM Explorer", {"bom": self.last_bom}),
			("BOM Operations Time", {}),
			("BOM Stock Analysis", {"bom": self.last_bom, "_optional": ["warehouse"]}),
			("Cost of Poor Quality Report", {"item": "_Test Item", "serial_no": "00"}),
			("Downtime Analysis", {}),
			(
				"Exponential Smoothing Forecasting",
				{
					"based_on_document": "Sales Order",
					"based_on_field": "Qty",
					"no_of_years": 3,
					"periodicity": "Yearly",
					"smoothing_constant": 0.3,
				},
			),
			("Job Card Summary", {"fiscal_year": "2021-2022"}),
			("Production Analytics", {"range": "Monthly"}),
			("Quality Inspection Summary", {}),
			("Process Loss Report", {}),
			("Work Order Stock Report", {}),
			("Work Order Summary", {"fiscal_year": "2021-2022", "age": 0}),
		]

		if frappe.db.a_row_exists("Production Plan"):
			self.REPORT_FILTER_TEST_CASES.append(
				("Production Plan Summary", {"production_plan": frappe.get_last_doc("Production Plan").name})
			)

		self.OPTIONAL_FILTERS = {
			"warehouse": "_Test Warehouse - _TC",
			"item": "_Test Item",
			"item_group": "_Test Item Group",
		}

	def test_execute_all_manufacturing_reports(self):
		"""Test that all script report in manufacturing modules are executable with supported filters"""
		for report, filter in self.REPORT_FILTER_TEST_CASES:
			with self.subTest(report=report):
				execute_script_report(
					report_name=report,
					module="Manufacturing",
					filters=filter,
					default_filters=self.DEFAULT_FILTERS,
					optional_filters=self.OPTIONAL_FILTERS if filter.get("_optional") else None,
				)

	def test_production_planning_report_aggregates_open_purchase_arrivals(self):
		from erpnext.buying.doctype.purchase_order.test_purchase_order import (
			create_pr_against_po,
			create_purchase_order,
		)
		from erpnext.manufacturing.doctype.production_plan.test_production_plan import make_bom
		from erpnext.manufacturing.report.production_planning_report.production_planning_report import (
			execute as run_report,
		)
		from erpnext.selling.doctype.sales_order.test_sales_order import make_sales_order
		from erpnext.stock.doctype.item.test_item import make_item

		suffix = frappe.generate_hash(length=6)
		fg_item = make_item(f"_Test PPR FG {suffix}", {"is_stock_item": 1}).name
		rm_item = make_item(f"_Test PPR RM {suffix}", {"is_stock_item": 1, "valuation_rate": 100}).name

		make_bom(item=fg_item, raw_materials=[rm_item], set_as_default_bom=1)
		so = make_sales_order(item_code=fg_item, qty=2, warehouse="_Test Warehouse - _TC")

		po1 = create_purchase_order(
			item_code=rm_item,
			qty=10,
			warehouse="_Test Warehouse - _TC",
			do_not_submit=True,
		)
		po1.items[0].schedule_date = add_days(nowdate(), 2)
		po1.save()
		po1.submit()
		create_pr_against_po(po1.name, received_qty=4)

		po2 = create_purchase_order(
			item_code=rm_item,
			qty=2,
			warehouse="_Test Warehouse - _TC",
			do_not_submit=True,
		)
		po2.items[0].schedule_date = add_days(nowdate(), 5)
		po2.save()
		po2.submit()

		_, data = run_report(
			{
				"company": "_Test Company",
				"based_on": "Sales Order",
				"order_by": "Delivery Date",
			}
		)

		row = next(
			row
			for row in data
			if row.get("name") == so.name
			and row.get("item_code") == rm_item
			and row.get("warehouse") == "_Test Warehouse - _TC"
		)

		self.assertEqual(getdate(row.arrival_date), getdate(po1.items[0].schedule_date))
		self.assertEqual(flt(row.arrival_qty), 8.0)
