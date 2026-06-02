# Copyright (c) 2017, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt


import copy
import hashlib
import json
from collections import defaultdict
from datetime import date as date_cls
from datetime import datetime as datetime_cls
from datetime import time

import frappe
from dateutil.relativedelta import relativedelta
from frappe import _, msgprint
from frappe.model.document import Document
from frappe.model.mapper import get_mapped_doc
from frappe.query_builder import Case
from frappe.query_builder.functions import IfNull, Sum
from frappe.utils import (
	add_days,
	ceil,
	cint,
	comma_and,
	flt,
	get_datetime,
	get_link_to_form,
	getdate,
	now_datetime,
	nowdate,
	parse_json,
)
from frappe.utils.csvutils import build_csv_response
from pypika.terms import ExistsCriterion

from erpnext.manufacturing.doctype.bom.bom import get_children as get_bom_children
from erpnext.manufacturing.doctype.bom.bom import validate_bom_no
from erpnext.manufacturing.doctype.manufacturing_settings.manufacturing_settings import (
	get_mins_between_operations,
)
from erpnext.manufacturing.doctype.work_order.work_order import get_item_details
from erpnext.setup.doctype.item_group.item_group import get_item_group_defaults
from erpnext.stock.doctype.stock_reservation_entry.stock_reservation_entry import StockReservation
from erpnext.stock.get_item_details import get_conversion_factor
from erpnext.stock.utils import get_or_make_bin
from erpnext.utilities.transaction_base import validate_uom_is_integer


MRP_CONFIDENCE_EXACT_OPERATION = "EXACT_OPERATION"
MRP_CONFIDENCE_BOM_NODE_START_CONSERVATIVE = "BOM_NODE_START_CONSERVATIVE"
MRP_CONFIDENCE_ROUTING_ESTIMATED = "ROUTING_ESTIMATED"
MRP_CONFIDENCE_ROUGH_CUT = "ROUGH_CUT"

MRP_ANCHOR_BACKWARD_FROM_DUE_DATE = "Backward From Due Date"
MRP_ANCHOR_FORWARD_FROM_PLANNED_START = "Forward From Planned Start"
MRP_ANCHOR_PARENT_REQUIREMENT = "Parent Requirement"
MRP_ANCHOR_CONSUMING_OPERATION = "Consuming Operation"

MRP_ANCHOR_CONFIDENCE_EXACT_DUE_DATE = "EXACT_DUE_DATE"
MRP_ANCHOR_CONFIDENCE_FALLBACK_START = "FALLBACK_START_ANCHOR"

MRP_TIMING_ON_TIME = "On Time"
MRP_TIMING_LATE_RELEASE = "Late Release"
MRP_TIMING_MANUFACTURING_START_IN_PAST = "Manufacturing Start In Past"
MRP_TIMING_INFEASIBLE_WINDOW = "Infeasible Window"

MRP_SCHEDULE_METADATA_FIELDS = (
	"due_at",
	"schedule_anchor_type",
	"schedule_anchor_at",
	"schedule_anchor_source",
	"schedule_anchor_confidence",
	"schedule_anchor_normalised_from_date",
	"earliest_start_at",
	"schedule_timing_status",
	"late_release_reason",
)

MFG_PP_OPERATION_MAPPING_FIXTURE = {
	"BOM-MDOG-ALPHA-004": {
		"MDOG-BODY-CORE-ASSY": "整機組裝",
		"MDOG-POWER-ASSY": "整機組裝",
		"MDOG-CONTROL-ASSY": "整機組裝",
		"MDOG-LEG-ASSY": "整機組裝",
		"MDOG-WIRING-HARNESS": "整機組裝",
		"MDOG-FASTENER-KIT": "整機組裝",
	},
	"BOM-MDOG-BODY-CORE-ASSY-002": {
		"MDOG-ALUMINUM-CHASSIS": "龍門銑面",
		"MDOG-THERMAL-PAD": "龍門鑽孔",
		"MDOG-FASTENER-KIT": "龍門鑽孔",
		"MDOG-WIRING-HARNESS": "龍門鑽孔",
	},
	"BOM-MDOG-CONTROL-ASSY-002": {
		"MDOG-MAIN-CONTROLLER": "組裝",
		"MDOG-IMU": "組裝",
		"MDOG-CAMERA": "組裝",
		"MDOG-WIRING-HARNESS": "組裝",
		"MDOG-ENCODER-BOARD": "組裝",
		"MDOG-CONTROL-PCBA": "組裝",
		"MDOG-FLEX-CABLE": "組裝",
		"MDOG-FASTENER-KIT": "組裝",
	},
	"BOM-MDOG-POWER-ASSY-002": {
		"MDOG-BATTERY-PACK": "組裝",
		"MDOG-BMS-BOARD": "組裝",
		"MDOG-BMS-PCBA": "組裝",
		"MDOG-CELL-PACK": "組裝",
		"MDOG-DC-DC-MODULE": "組裝",
		"MDOG-FUSE": "組裝",
		"MDOG-FASTENER-KIT": "組裝",
	},
	"BOM-MDOG-JOINT-ACT-ASSY-002": {
		"MDOG-SERVO-PACK-ASSY": "組裝",
		"MDOG-DRIVE-LINK": "龍門銑面",
		"MDOG-FASTENER-KIT": "組裝",
	},
	"BOM-MDOG-LEG-ASSY-003": {
		"MDOG-JOINT-ACT-ASSY": "組裝",
		"MDOG-LEG-FRAME": "龍門鑽孔",
		"MDOG-FOOT-SENSOR": "組裝",
		"MDOG-FASTENER-KIT": "組裝",
	},
	"BOM-MDOG-PLANET-GEAR-ASSY-002": {
		"MDOG-SUN-GEAR": "車削外徑",
		"MDOG-RING-GEAR": "車削外徑",
		"MDOG-CARRIER": "車削外徑",
		"MDOG-PLANET-GEAR-SET": "組裝",
		"MDOG-NEEDLE-BEARING": "組裝",
	},
	"BOM-MDOG-SERVO-PACK-ASSY-002": {
		"MDOG-PLANET-GEAR-ASSY": "組裝",
		"MDOG-BLDC-MOTOR": "組裝",
		"MDOG-ENCODER-BOARD": "組裝",
		"MDOG-FASTENER-KIT": "組裝",
	},
}


class ProductionPlan(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		from erpnext.manufacturing.doctype.material_request_plan_item.material_request_plan_item import (
			MaterialRequestPlanItem,
		)
		from erpnext.manufacturing.doctype.production_plan_item.production_plan_item import ProductionPlanItem
		from erpnext.manufacturing.doctype.production_plan_item_reference.production_plan_item_reference import (
			ProductionPlanItemReference,
		)
		from erpnext.manufacturing.doctype.production_plan_material_request.production_plan_material_request import (
			ProductionPlanMaterialRequest,
		)
		from erpnext.manufacturing.doctype.production_plan_material_request_warehouse.production_plan_material_request_warehouse import (
			ProductionPlanMaterialRequestWarehouse,
		)
		from erpnext.manufacturing.doctype.production_plan_sales_order.production_plan_sales_order import (
			ProductionPlanSalesOrder,
		)
		from erpnext.manufacturing.doctype.production_plan_sub_assembly_item.production_plan_sub_assembly_item import (
			ProductionPlanSubAssemblyItem,
		)

		amended_from: DF.Link | None
		combine_items: DF.Check
		combine_sub_items: DF.Check
		company: DF.Link
		consider_minimum_order_qty: DF.Check
		customer: DF.Link | None
		for_warehouse: DF.Link | None
		mrp_warehouse_scope: DF.Literal["For Warehouse", "All Eligible Warehouses", "Selected Warehouses"]
		from_date: DF.Date | None
		from_delivery_date: DF.Date | None
		get_items_from: DF.Literal["", "Sales Order", "Material Request"]
		ignore_existing_ordered_qty: DF.Check
		include_non_stock_items: DF.Check
		include_safety_stock: DF.Check
		include_subcontracted_items: DF.Check
		item_code: DF.Link | None
		material_requests: DF.Table[ProductionPlanMaterialRequest]
		mr_items: DF.Table[MaterialRequestPlanItem]
		naming_series: DF.Literal["MFG-PP-.YYYY.-"]
		po_items: DF.Table[ProductionPlanItem]
		posting_date: DF.Date
		prod_plan_references: DF.Table[ProductionPlanItemReference]
		project: DF.Link | None
		reserve_stock: DF.Check
		sales_order_status: DF.Literal["", "To Deliver and Bill", "To Bill", "To Deliver"]
		sales_orders: DF.Table[ProductionPlanSalesOrder]
		skip_available_sub_assembly_item: DF.Check
		status: DF.Literal[
			"",
			"Draft",
			"Submitted",
			"Not Started",
			"In Process",
			"Completed",
			"Closed",
			"Cancelled",
			"Material Requested",
		]
		sub_assembly_items: DF.Table[ProductionPlanSubAssemblyItem]
		sub_assembly_warehouse: DF.Link | None
		to_date: DF.Date | None
		to_delivery_date: DF.Date | None
		total_planned_qty: DF.Float
		total_produced_qty: DF.Float
		warehouse: DF.Link | None
		warehouses: DF.TableMultiSelect[ProductionPlanMaterialRequestWarehouse]
	# end: auto-generated types

	def onload(self):
		self.set_onload(
			"enable_stock_reservation",
			frappe.db.get_single_value("Stock Settings", "enable_stock_reservation"),
		)

	def on_discard(self):
		self.db_set("status", "Cancelled")

	def validate(self):
		self.set_pending_qty_in_row_without_reference()
		self.calculate_total_planned_qty()
		self.set_status()
		self._rename_temporary_references()
		validate_uom_is_integer(self, "stock_uom", "planned_qty")
		self.validate_sales_orders()
		self.validate_material_request_type()
		self.validate_mrp_warehouse_scope()
		self.set_material_requirement_events_from_mr_items()
		self.enable_auto_reserve_stock()

	def enable_auto_reserve_stock(self):
		if self.is_new() and frappe.db.get_single_value("Stock Settings", "auto_reserve_stock"):
			self.reserve_stock = 1

	def validate_material_request_type(self):
		for row in self.get("mr_items"):
			if row.from_warehouse and row.material_request_type != "Material Transfer":
				row.from_warehouse = ""

	def validate_mrp_warehouse_scope(self):
		if self.get("mrp_warehouse_scope") == "Selected Warehouses" and not self.get("warehouses"):
			frappe.throw(_("Please select at least one MRP Scope Warehouse."))

		if self.get("mrp_warehouse_scope") == "Selected Warehouses":
			get_mrp_scope_warehouses(self)

	def set_material_requirement_events_from_mr_items(self):
		if not self.meta.get_field("material_requirement_events"):
			return

		self.set("material_requirement_events", [])
		for mr_item in self.get("mr_items"):
			if not mr_item.get("requirement_event_trace"):
				continue

			for event in parse_json(mr_item.requirement_event_trace) or []:
				self.append(
					"material_requirement_events",
					{
						"item_code": event.get("item_code"),
						"warehouse": event.get("warehouse"),
						"source_warehouse": event.get("source_warehouse"),
							"required_qty": event.get("required_qty"),
							"required_at": event.get("required_at"),
							"release_at": event.get("release_at"),
							"release_date": event.get("release_date"),
							"allocated_qty": event.get("allocated_qty"),
							"shortage_qty": event.get("shortage_qty"),
							"late_supply_qty": event.get("late_supply_qty"),
							"late_supply_summary": event.get("late_supply_summary"),
						"parent_item_code": event.get("parent_item_code"),
						"main_item_code": event.get("main_item_code"),
						"bom_no": event.get("bom_no"),
						"bom_path": event.get("bom_path"),
						"bom_level": event.get("bom_level"),
						"operation": event.get("operation"),
						"operation_row_id": event.get("operation_row_id"),
							"material_request_type": event.get("material_request_type"),
							"sales_order": event.get("sales_order"),
							"sales_order_item": event.get("sales_order_item"),
							"schedule_confidence": event.get("schedule_confidence"),
							"fallback_reason": event.get("fallback_reason"),
							**_get_mrp_schedule_metadata(event),
							"mr_item_reference": mr_item.name,
						},
					)

	@frappe.whitelist()
	def get_mrp_proposals(self):
		proposals = get_mrp_work_order_proposals(self.as_dict())

		if self.meta.get_field("mrp_work_order_proposals"):
			self.set("mrp_work_order_proposals", [])
			for row in proposals.get("work_order_proposals", []):
				self.append("mrp_work_order_proposals", row)

		if self.meta.get_field("mrp_operation_proposals"):
			self.set("mrp_operation_proposals", [])
			for row in proposals.get("operation_proposals", []):
				self.append("mrp_operation_proposals", row)

		return proposals

	@frappe.whitelist()
	def create_draft_work_orders_from_mrp_proposals(self):
		if self.is_new():
			frappe.throw(_("Save the Production Plan before creating Draft Work Orders."))

		if not self.get("mrp_work_order_proposals"):
			self.get_mrp_proposals()

		created_work_orders = []
		for proposal in self.get("mrp_work_order_proposals"):
			if proposal.get("proposal_status") == "Converted" and proposal.get("created_work_order"):
				continue

			if flt(proposal.get("shortage_qty")) <= 0:
				proposal.proposal_status = "Skipped"
				continue

			existing_work_order = _get_existing_work_order_for_mrp_proposal(proposal)
			if existing_work_order:
				proposal.proposal_status = "Converted"
				proposal.created_work_order = existing_work_order
				continue

			work_order_data = _get_work_order_data_from_mrp_proposal(self, proposal)
			work_order = self.create_work_order(work_order_data)
			if work_order:
				proposal.proposal_status = "Converted"
				proposal.created_work_order = work_order
				created_work_orders.append(work_order)

		self.save(ignore_permissions=True)
		self.show_list_created_message("Work Order", created_work_orders)
		if not created_work_orders:
			frappe.msgprint(_("No Draft Work Orders were created"))

		return created_work_orders

	@frappe.whitelist()
	def get_mrp_gantt_data(self):
		return get_mrp_gantt_data_for_production_plan(self)

	@frappe.whitelist()
	def validate_sales_orders(self, sales_order=None):
		sales_orders = []

		if sales_order:
			sales_orders.append(sales_order)
		else:
			sales_orders = [row.sales_order for row in self.sales_orders if row.sales_order]

		data = sales_order_query(filters={"company": self.company, "sales_orders": sales_orders})

		title = _("Production Plan Already Submitted")
		if not data and sales_orders:
			msg = _("No items are available in the sales order {0} for production").format(sales_orders[0])
			if len(sales_orders) > 1:
				sales_orders = ", ".join(sales_orders)
				msg = _("No items are available in sales orders {0} for production").format(sales_orders)

			frappe.throw(msg, title=title)

		data = [d[0] for d in data]

		for sales_order in sales_orders:
			if sales_order not in data:
				frappe.throw(
					_("No items are available in the sales order {0} for production").format(sales_order),
					title=title,
				)

	def set_pending_qty_in_row_without_reference(self):
		"Set Pending Qty in independent rows (not from SO or MR)."
		if self.docstatus > 0:  # set only to initialise value before submit
			return

		for item in self.po_items:
			if not item.get("sales_order") or not item.get("material_request"):
				item.pending_qty = item.planned_qty

	def calculate_total_planned_qty(self):
		self.total_planned_qty = 0
		for d in self.po_items:
			self.total_planned_qty += flt(d.planned_qty)

	def validate_data(self):
		for d in self.get("po_items"):
			if not d.bom_no:
				frappe.throw(_("Please select BOM for Item in Row {0}").format(d.idx))
			else:
				validate_bom_no(d.item_code, d.bom_no)

			if not flt(d.planned_qty):
				frappe.throw(_("Please enter Planned Qty for Item {0} at row {1}").format(d.item_code, d.idx))

	def _rename_temporary_references(self):
		"""po_items and sub_assembly_items items are both constructed client side without saving.

		Attempt to fix linkages by using temporary names to map final row names.
		"""
		new_name_map = {d.temporary_name: d.name for d in self.po_items if d.temporary_name}
		actual_names = {d.name for d in self.po_items}

		for sub_assy in self.sub_assembly_items:
			if sub_assy.production_plan_item not in actual_names:
				sub_assy.production_plan_item = new_name_map.get(sub_assy.production_plan_item)

	@frappe.whitelist()
	def get_open_sales_orders(self):
		"""Pull sales orders  which are pending to deliver based on criteria selected"""
		open_so = get_sales_orders(self)

		if open_so:
			self.add_so_in_table(open_so)
		else:
			frappe.msgprint(_("Sales orders are not available for production"))

	def add_so_in_table(self, open_so):
		"""Add sales orders in the table"""
		self.set("sales_orders", [])

		for data in open_so:
			self.append(
				"sales_orders",
				{
					"sales_order": data.name,
					"sales_order_date": data.transaction_date,
					"customer": data.customer,
					"grand_total": data.base_grand_total,
				},
			)

	@frappe.whitelist()
	def get_pending_material_requests(self):
		"""Pull Material Requests that are pending based on criteria selected"""

		bom = frappe.qb.DocType("BOM")
		mr = frappe.qb.DocType("Material Request")
		mr_item = frappe.qb.DocType("Material Request Item")

		pending_mr_query = (
			frappe.qb.from_(mr)
			.from_(mr_item)
			.select(mr.name, mr.transaction_date)
			.distinct()
			.where(
				(mr_item.parent == mr.name)
				& (mr.material_request_type == "Manufacture")
				& (mr.docstatus == 1)
				& (mr.status != "Stopped")
				& (mr.company == self.company)
				& (mr_item.qty > IfNull(mr_item.ordered_qty, 0))
				& (
					ExistsCriterion(
						frappe.qb.from_(bom)
						.select(bom.name)
						.where((bom.item == mr_item.item_code) & (bom.is_active == 1))
					)
				)
			)
		)

		if self.from_date:
			pending_mr_query = pending_mr_query.where(mr.transaction_date >= self.from_date)

		if self.to_date:
			pending_mr_query = pending_mr_query.where(mr.transaction_date <= self.to_date)

		if self.warehouse:
			pending_mr_query = pending_mr_query.where(mr_item.warehouse == self.warehouse)

		if self.item_code:
			pending_mr_query = pending_mr_query.where(mr_item.item_code == self.item_code)

		pending_mr = pending_mr_query.run(as_dict=True)

		self.add_mr_in_table(pending_mr)

	def add_mr_in_table(self, pending_mr):
		"""Add Material Requests in the table"""
		self.set("material_requests", [])

		for data in pending_mr:
			self.append(
				"material_requests",
				{"material_request": data.name, "material_request_date": data.transaction_date},
			)

	@frappe.whitelist()
	def combine_so_items(self):
		if self.combine_items and self.po_items and len(self.po_items) > 0:
			items = []
			for row in self.po_items:
				items.append(
					frappe._dict(
						{
							"parent": row.sales_order,
							"item_code": row.item_code,
							"warehouse": row.warehouse,
							"qty": row.pending_qty,
							"pending_qty": row.pending_qty,
							"conversion_factor": 1.0,
							"description": row.description,
							"bom_no": row.bom_no,
						}
					)
				)

			self.set("po_items", [])
			self.add_items(items)
		else:
			self.get_items()

	@frappe.whitelist()
	def get_items(self):
		self.set("po_items", [])
		if self.get_items_from == "Sales Order":
			self.get_so_items()

		elif self.get_items_from == "Material Request":
			self.get_mr_items()

	def get_so_mr_list(self, field, table):
		"""Returns a list of Sales Orders or Material Requests from the respective tables"""
		so_mr_list = [d.get(field) for d in self.get(table) if d.get(field)]
		return so_mr_list

	def get_bom_item_condition(self):
		"""Check if Item or if its Template has a BOM."""
		bom_item_condition = None
		has_bom = frappe.db.exists({"doctype": "BOM", "item": self.item_code, "docstatus": 1})

		if not has_bom:
			bom = frappe.qb.DocType("BOM")
			template_item = frappe.db.get_value("Item", self.item_code, ["variant_of"])
			bom_item_condition = bom.item == template_item or None

		return bom_item_condition

	def get_so_items(self):
		# Check for empty table or empty rows
		if not self.get("sales_orders") or not self.get_so_mr_list("sales_order", "sales_orders"):
			frappe.throw(_("Please fill the Sales Orders table"), title=_("Sales Orders Required"))

		so_list = self.get_so_mr_list("sales_order", "sales_orders")

		bom = frappe.qb.DocType("BOM")
		so_item = frappe.qb.DocType("Sales Order Item")

		items_subquery = frappe.qb.from_(bom).select(bom.name).where(bom.is_active == 1)
		items_query = (
			frappe.qb.from_(so_item)
			.select(
				so_item.parent,
				so_item.item_code,
				so_item.warehouse,
				(so_item.stock_qty - so_item.stock_reserved_qty).as_("qty"),
				so_item.work_order_qty,
				so_item.delivered_qty,
				so_item.conversion_factor,
				so_item.description,
				so_item.name,
				so_item.bom_no,
			)
			.distinct()
			.where(
				(so_item.parent.isin(so_list))
				& (so_item.docstatus == 1)
				& ((so_item.stock_qty - so_item.stock_reserved_qty) > so_item.work_order_qty)
			)
		)

		if self.item_code and frappe.db.exists("Item", self.item_code):
			items_query = items_query.where(so_item.item_code == self.item_code)
			items_subquery = items_subquery.where(
				self.get_bom_item_condition() or bom.item == so_item.item_code
			)

		items_query = items_query.where(ExistsCriterion(items_subquery))

		items = items_query.run(as_dict=True)

		for item in items:
			item.pending_qty = flt(item.qty) - max(
				item.work_order_qty, flt(item.delivered_qty) * item.conversion_factor, 0
			)

		pi = frappe.qb.DocType("Packed Item")

		pending_qty = (
			frappe.qb.terms.Case()
			.when(
				(so_item.work_order_qty > so_item.delivered_qty),
				(((so_item.qty - so_item.work_order_qty) * pi.qty) / so_item.qty),
			)
			.else_(((so_item.qty - so_item.delivered_qty) * pi.qty) / so_item.qty)
		)

		packed_items_query = (
			frappe.qb.from_(so_item)
			.from_(pi)
			.select(
				pi.parent,
				pi.item_code,
				pi.warehouse.as_("warehouse"),
				pending_qty.as_("pending_qty"),
				pi.parent_item,
				pi.description,
				so_item.name,
			)
			.distinct()
			.where(
				(so_item.parent == pi.parent)
				& (so_item.docstatus == 1)
				& (pi.parent_item == so_item.item_code)
				& (so_item.parent.isin(so_list))
				& (
					(
						(so_item.work_order_qty > so_item.delivered_qty)
						& (so_item.qty > so_item.work_order_qty)
					)
					| (
						(so_item.work_order_qty <= so_item.delivered_qty)
						& (so_item.qty > so_item.delivered_qty)
					)
				)
				& (
					ExistsCriterion(
						frappe.qb.from_(bom)
						.select(bom.name)
						.where((bom.item == pi.item_code) & (bom.is_active == 1))
					)
				)
			)
		)

		if self.item_code:
			packed_items_query = packed_items_query.where(so_item.item_code == self.item_code)

		packed_items = packed_items_query.run(as_dict=True)

		self.add_items(items + packed_items)
		self.calculate_total_planned_qty()

	def get_mr_items(self):
		# Check for empty table or empty rows
		if not self.get("material_requests") or not self.get_so_mr_list(
			"material_request", "material_requests"
		):
			frappe.throw(_("Please fill the Material Requests table"), title=_("Material Requests Required"))

		mr_list = self.get_so_mr_list("material_request", "material_requests")

		bom = frappe.qb.DocType("BOM")
		mr_item = frappe.qb.DocType("Material Request Item")

		items_query = (
			frappe.qb.from_(mr_item)
			.select(
				mr_item.parent,
				mr_item.name,
				mr_item.item_code,
				mr_item.warehouse,
				mr_item.description,
				mr_item.bom_no,
				((mr_item.qty - mr_item.ordered_qty) * mr_item.conversion_factor).as_("pending_qty"),
			)
			.distinct()
			.where(
				(mr_item.parent.isin(mr_list))
				& (mr_item.docstatus == 1)
				& (mr_item.qty > mr_item.ordered_qty)
				& (
					ExistsCriterion(
						frappe.qb.from_(bom)
						.select(bom.name)
						.where((bom.item == mr_item.item_code) & (bom.is_active == 1))
					)
				)
			)
		)

		if self.item_code:
			items_query = items_query.where(mr_item.item_code == self.item_code)

		items = items_query.run(as_dict=True)

		self.add_items(items)
		self.calculate_total_planned_qty()

	def add_items(self, items):
		refs = {}
		for data in items:
			if not data.pending_qty:
				continue

			item_details = get_item_details(data.item_code, throw=False)
			if self.combine_items:
				bom_no = item_details.get("bom_no")
				if data.get("bom_no"):
					bom_no = data.get("bom_no")

				if bom_no in refs:
					refs[bom_no]["so_details"].append(
						{"sales_order": data.parent, "sales_order_item": data.name, "qty": data.pending_qty}
					)
					refs[bom_no]["qty"] += data.pending_qty
					continue

				else:
					refs[bom_no] = {
						"qty": data.pending_qty,
						"po_item_ref": data.name,
						"so_details": [],
					}
					refs[bom_no]["so_details"].append(
						{"sales_order": data.parent, "sales_order_item": data.name, "qty": data.pending_qty}
					)

			bom_no = data.bom_no or item_details and item_details.get("bom_no") or ""
			if not bom_no:
				continue

			pi = self.append(
				"po_items",
				{
					"warehouse": data.warehouse,
					"item_code": data.item_code,
					"description": data.description or item_details.description,
					"stock_uom": item_details and item_details.stock_uom or "",
					"bom_no": bom_no,
					"planned_qty": data.pending_qty,
					"pending_qty": data.pending_qty,
					"planned_start_date": now_datetime(),
					"product_bundle_item": data.parent_item,
				},
			)
			pi._set_defaults()

			if self.get_items_from == "Sales Order":
				pi.sales_order = data.parent
				pi.sales_order_item = data.name
				pi.description = data.description

			elif self.get_items_from == "Material Request":
				pi.material_request = data.parent
				pi.material_request_item = data.name
				pi.description = data.description

		if refs:
			for po_item in self.po_items:
				po_item.planned_qty = refs[po_item.bom_no]["qty"]
				po_item.pending_qty = refs[po_item.bom_no]["qty"]
				po_item.sales_order = ""
			self.add_pp_ref(refs)

	def add_pp_ref(self, refs):
		for bom_no in refs:
			for so_detail in refs[bom_no]["so_details"]:
				self.append(
					"prod_plan_references",
					{
						"item_reference": refs[bom_no]["po_item_ref"],
						"sales_order": so_detail["sales_order"],
						"sales_order_item": so_detail["sales_order_item"],
						"qty": so_detail["qty"],
					},
				)

	def calculate_total_produced_qty(self):
		self.total_produced_qty = 0
		for d in self.po_items:
			self.total_produced_qty += flt(d.produced_qty)

		self.db_set("total_produced_qty", self.total_produced_qty, update_modified=False)

	def update_produced_pending_qty(self, produced_qty, production_plan_item):
		for data in self.po_items:
			if data.name == production_plan_item:
				data.produced_qty = produced_qty
				data.pending_qty = flt(data.planned_qty - produced_qty)
				data.db_update()

		self.calculate_total_produced_qty()
		self.set_status()
		self.db_set("status", self.status)

	def on_submit(self):
		self.update_bin_qty()
		self.update_sales_order()
		self.add_reference_to_raw_materials()
		self.update_stock_reservation()

	def on_cancel(self):
		self.db_set("status", "Cancelled")
		self.delete_draft_work_order()
		self.update_bin_qty()
		self.update_sales_order()
		self.update_stock_reservation()

	def update_stock_reservation(self):
		if not self.reserve_stock:
			return

		make_stock_reservation_entries(self)

	def add_reference_to_raw_materials(self):
		for item in self.mr_items:
			if reference := next(
				(
					sa_item.name
					for sa_item in self.sub_assembly_items
					if sa_item.production_item == item.main_item_code and sa_item.bom_no == item.from_bom
				),
				None,
			):
				item.db_set("sub_assembly_item_reference", reference)
			elif (
				self.reserve_stock
				and item.main_item_code
				and item.from_bom
				and item.main_item_code != frappe.get_cached_value("BOM", item.from_bom, "item")
			):
				frappe.throw(
					_(
						"Sub assembly item references are missing. Please fetch the sub assemblies and raw materials again."
					)
				)

	def update_sales_order(self):
		sales_orders = [row.sales_order for row in self.po_items if row.sales_order]
		if sales_orders:
			so_wise_planned_qty = self.get_so_wise_planned_qty(sales_orders)

			for row in self.po_items:
				if not row.sales_order and not row.sales_order_item:
					continue

				key = (row.sales_order, row.sales_order_item)
				frappe.db.set_value(
					"Sales Order Item",
					row.sales_order_item,
					"production_plan_qty",
					flt(so_wise_planned_qty.get(key)),
				)

	@staticmethod
	def get_so_wise_planned_qty(sales_orders):
		so_wise_planned_qty = frappe._dict()
		data = frappe.get_all(
			"Production Plan Item",
			fields=["sales_order", "sales_order_item", {"SUM": "planned_qty", "as": "qty"}],
			filters={
				"sales_order": ("in", sales_orders),
				"docstatus": 1,
				"sales_order_item": ("is", "set"),
			},
			group_by="sales_order, sales_order_item",
		)

		for row in data:
			key = (row.sales_order, row.sales_order_item)
			so_wise_planned_qty[key] = row.qty

		return so_wise_planned_qty

	def update_bin_qty(self):
		for d in self.mr_items:
			if d.warehouse:
				bin_name = get_or_make_bin(d.item_code, d.warehouse)
				bin = frappe.get_doc("Bin", bin_name, for_update=True)
				bin.update_reserved_qty_for_production_plan()

		for d in self.sub_assembly_items:
			if d.fg_warehouse and d.type_of_manufacturing == "In House":
				bin_name = get_or_make_bin(d.production_item, d.fg_warehouse)
				bin = frappe.get_doc("Bin", bin_name, for_update=True)
				bin.update_reserved_qty_for_for_sub_assembly()

	def delete_draft_work_order(self):
		for d in frappe.get_all(
			"Work Order", fields=["name"], filters={"docstatus": 0, "production_plan": ("=", self.name)}
		):
			frappe.delete_doc("Work Order", d.name)

	@frappe.whitelist()
	def set_status(self, close=None, update_bin=False):
		self.status = {0: "Draft", 1: "Submitted", 2: "Cancelled"}.get(self.docstatus)

		if close:
			self.db_set("status", "Closed")
			self.update_bin_qty()
			return

		if self.total_produced_qty > 0:
			self.status = "In Process"
			if self.all_items_completed():
				self.status = "Completed"

		if self.status != "Completed":
			self.update_requested_status()
			self.update_ordered_status()

		if close is not None:
			self.db_set("status", self.status)

		if update_bin and self.docstatus == 1 and self.status != "Completed":
			self.update_bin_qty()

	def update_ordered_status(self):
		for child_table in ["po_items", "sub_assembly_items"]:
			for item in self.get(child_table):
				if item.ordered_qty:
					self.status = "In Process"
					return

	def update_requested_status(self):
		for d in self.mr_items:
			if d.requested_qty:
				self.status = "Material Requested"
				break

	def get_production_items(self):
		item_dict = {}

		for d in self.po_items:
			item_details = {
				"production_item": d.item_code,
				"use_multi_level_bom": d.include_exploded_items,
				"sales_order": d.sales_order,
				"sales_order_item": d.sales_order_item,
				"material_request": d.material_request,
				"material_request_item": d.material_request_item,
				"bom_no": d.bom_no,
				"description": d.description,
				"stock_uom": d.stock_uom,
				"company": self.company,
				"source_warehouse": frappe.get_value("BOM", d.bom_no, "default_source_warehouse"),
				"fg_warehouse": d.warehouse,
				"production_plan": self.name,
				"production_plan_item": d.name,
				"product_bundle_item": d.product_bundle_item,
				"planned_start_date": d.planned_start_date,
				"project": self.project,
			}

			key = (d.item_code, d.sales_order, d.sales_order_item, d.warehouse, d.planned_start_date)
			if self.combine_items:
				key = (d.item_code, d.sales_order, d.warehouse, d.planned_start_date)

			if not d.sales_order:
				key = (d.name, d.item_code, d.warehouse, d.planned_start_date)

			if not item_details["project"] and d.sales_order:
				item_details["project"] = frappe.get_cached_value("Sales Order", d.sales_order, "project")

			if self.get_items_from == "Material Request":
				item_details.update({"qty": d.planned_qty})
				item_dict[
					(d.item_code, d.material_request_item, d.warehouse, d.planned_start_date)
				] = item_details
			else:
				item_details.update(
					{
						"qty": flt(item_dict.get(key, {}).get("qty"))
						+ (flt(d.planned_qty) - flt(d.ordered_qty))
					}
				)
				item_dict[key] = item_details

		return item_dict

	@frappe.whitelist()
	def make_work_order(self):
		from erpnext.manufacturing.doctype.work_order.work_order import get_default_warehouse

		wo_list, po_list = [], []
		subcontracted_po = {}
		default_warehouses = get_default_warehouse(self.company)

		self.make_work_order_for_finished_goods(wo_list, default_warehouses)
		self.make_work_order_for_subassembly_items(wo_list, subcontracted_po, default_warehouses)
		self.make_subcontracted_purchase_order(subcontracted_po, po_list)
		self.show_list_created_message("Work Order", wo_list)
		self.show_list_created_message("Purchase Order", po_list)

		if not wo_list:
			frappe.msgprint(_("No Work Orders were created"))

		if not po_list:
			frappe.msgprint(_("No Purchase Orders were created"))

	def make_work_order_for_finished_goods(self, wo_list, default_warehouses):
		items_data = self.get_production_items()

		for _key, item in items_data.items():
			if self.sub_assembly_items:
				item["use_multi_level_bom"] = 0

			set_default_warehouses(item, default_warehouses)
			work_order = self.create_work_order(item)
			if work_order:
				wo_list.append(work_order)

	def make_work_order_for_subassembly_items(self, wo_list, subcontracted_po, default_warehouses):
		for row in self.sub_assembly_items:
			if row.type_of_manufacturing == "Subcontract":
				subcontracted_po.setdefault(row.supplier, []).append(row)
				continue

			if row.type_of_manufacturing == "Material Request":
				continue

			work_order_data = {
				"source_warehouse": frappe.get_value("BOM", row.bom_no, "default_source_warehouse"),
				"wip_warehouse": default_warehouses.get("wip_warehouse"),
				"fg_warehouse": default_warehouses.get("fg_warehouse"),
				"scrap_warehouse": default_warehouses.get("scrap_warehouse"),
				"company": self.get("company"),
			}

			if flt(row.qty) <= flt(row.ordered_qty):
				continue

			self.prepare_data_for_sub_assembly_items(row, work_order_data)

			if work_order_data.get("qty") <= 0:
				continue

			work_order = self.create_work_order(work_order_data)
			if work_order:
				wo_list.append(work_order)

	def prepare_data_for_sub_assembly_items(self, row, wo_data):
		for field in [
			"production_item",
			"item_name",
			"qty",
			"fg_warehouse",
			"description",
			"bom_no",
			"stock_uom",
			"bom_level",
			"schedule_date",
			"sales_order",
			"sales_order_item",
		]:
			if row.get(field):
				wo_data[field] = row.get(field)

		wo_data["qty"] = flt(row.get("qty")) - flt(row.get("ordered_qty"))

		wo_data.update(
			{
				"use_multi_level_bom": 0,
				"production_plan": self.name,
				"production_plan_sub_assembly_item": row.name,
			}
		)

	def make_subcontracted_purchase_order(self, subcontracted_po, purchase_orders):
		if not subcontracted_po:
			return

		def calculate_sub_assembly_items():
			items_to_remove = defaultdict(list)
			for supplier, items in subcontracted_po.items():
				for item in items:
					if item.qty == item.received_qty:
						items_to_remove[supplier].append(item)
					elif item.received_qty:
						item.qty -= item.received_qty

				subcontracted_po[supplier] = [item for item in items if item not in items_to_remove[supplier]]

			return {key: value for key, value in subcontracted_po.items() if value}

		subcontracted_po = calculate_sub_assembly_items()

		for supplier, po_list in subcontracted_po.items():
			po = frappe.new_doc("Purchase Order")
			po.company = self.company
			po.supplier = supplier
			po.schedule_date = getdate(po_list[0].schedule_date) if po_list[0].schedule_date else nowdate()
			po.is_subcontracted = 1
			for row in po_list:
				po_data = {
					"fg_item": row.production_item,
					"warehouse": row.fg_warehouse,
					"production_plan_sub_assembly_item": row.name,
					"bom": row.bom_no,
					"production_plan": self.name,
					"fg_item_qty": row.qty,
				}

				for field in [
					"schedule_date",
					"qty",
					"description",
					"production_plan_item",
					"sales_order",
					"sales_order_item",
				]:
					po_data[field] = row.get(field)

				po.append("items", po_data)

			po.set_service_items_for_finished_goods()
			po.set_missing_values()
			po.flags.ignore_mandatory = True
			po.flags.ignore_validate = True
			po.insert()
			purchase_orders.append(po.name)

	def show_list_created_message(self, doctype, doc_list=None):
		if not doc_list:
			return

		frappe.flags.mute_messages = False
		if doc_list:
			doc_list = [get_link_to_form(doctype, p) for p in doc_list]
			msgprint(_("{0} created").format(comma_and(doc_list)))

	def create_work_order(self, item):
		from erpnext.manufacturing.doctype.work_order.work_order import OverProductionError

		if flt(item.get("qty")) <= 0:
			return

		wo = frappe.new_doc("Work Order")
		wo.update(item)
		if not wo.source_warehouse:
			wo.source_warehouse = item.get("fg_warehouse")

		wo.reserve_stock = self.reserve_stock
		wo.planned_start_date = item.get("planned_start_date") or item.get("schedule_date")

		if item.get("warehouse"):
			wo.fg_warehouse = item.get("warehouse")

		wo.set_work_order_operations()
		wo.set_required_items(reset_source_warehouse=True)

		try:
			wo.flags.ignore_mandatory = True
			wo.flags.ignore_validate = True
			wo.company = self.company
			wo.insert()
			return wo.name
		except OverProductionError:
			pass

	def validate_mr_subcontracted(self):
		for row in self.mr_items:
			if row.material_request_type == "Subcontracting":
				if not frappe.db.get_value("Item", row.item_code, "is_sub_contracted_item"):
					frappe.throw(
						_("Item {0} is not a subcontracted item").format(row.item_code),
						title=_("Invalid Item"),
					)

	@frappe.whitelist()
	def make_material_request(self):
		self.validate_mr_subcontracted()

		"""Create Material Requests grouped by Sales Order and Material Request Type"""
		material_request_list = []
		material_request_map = {}

		if all([item.requested_qty == item.quantity for item in self.mr_items]):
			msgprint(_("All items are already requested"))
			return

		for item in self.mr_items:
			if item.quantity == item.requested_qty:
				continue

			item_doc = frappe.get_cached_doc("Item", item.item_code)

			material_request_type = item.material_request_type or item_doc.default_material_request_type

			# key for Sales Order:Material Request Type:Customer
			key = "{}:{}:{}".format(item.sales_order, material_request_type, "")
			schedule_date = item.schedule_date or add_days(nowdate(), cint(item_doc.lead_time_days))

			if key not in material_request_map:
				# make a new MR for the combination
				material_request_map[key] = frappe.new_doc("Material Request")
				material_request = material_request_map[key]
				material_request.update(
					{
						"transaction_date": nowdate(),
						"status": "Draft",
						"company": self.company,
						"material_request_type": material_request_type,
					}
				)
				material_request_list.append(material_request)
			else:
				material_request = material_request_map[key]

			# add item
			material_request.append(
				"items",
				{
					"item_code": item.item_code,
					"from_warehouse": item.from_warehouse
					if material_request_type == "Material Transfer"
					else None,
					"qty": item.quantity - item.requested_qty,
					"uom": item.uom,
					"schedule_date": schedule_date,
					"warehouse": item.warehouse,
					"sales_order": item.sales_order,
					"production_plan": self.name,
					"material_request_plan_item": item.name,
					"project": frappe.db.get_value("Sales Order", item.sales_order, "project")
					if item.sales_order
					else None,
				},
			)

		for material_request in material_request_list:
			# submit
			material_request.flags.ignore_permissions = 1
			material_request.run_method("set_missing_values")

			material_request.save()
			if self.get("submit_material_request"):
				material_request.submit()

		frappe.flags.mute_messages = False

		if material_request_list:
			material_request_list = [
				get_link_to_form("Material Request", m.name) for m in material_request_list
			]
			msgprint(_("{0} created").format(comma_and(material_request_list)))
		else:
			msgprint(_("No material request created"))

	@frappe.whitelist()
	def get_sub_assembly_items(self, manufacturing_type=None):
		"Fetch sub assembly items and optionally combine them."
		self.sub_assembly_items = []
		sub_assembly_items_store = []  # temporary store to process all subassembly items
		bin_details = frappe._dict()

		track_semi_finished_goods = True
		mrp_scope_warehouses = None
		if self.skip_available_sub_assembly_item:
			if (self.mrp_warehouse_scope or "For Warehouse") in (
				"All Eligible Warehouses",
				"Selected Warehouses",
			):
				mrp_scope_warehouses = get_mrp_scope_warehouses(
					self, include_target_warehouse=self.sub_assembly_warehouse
				)
			else:
				mrp_scope_warehouses = [self.sub_assembly_warehouse] if self.sub_assembly_warehouse else None

		for row in self.po_items:
			if self.skip_available_sub_assembly_item and not self.sub_assembly_warehouse:
				frappe.throw(_("Row #{0}: Please select the Sub Assembly Warehouse").format(row.idx))

			if not row.item_code:
				frappe.throw(_("Row #{0}: Please select Item Code in Assembly Items").format(row.idx))

			if not row.bom_no:
				frappe.throw(_("Row #{0}: Please select the BOM No in Assembly Items").format(row.idx))

			if frappe.db.get_value("BOM", row.bom_no, "track_semi_finished_goods"):
				frappe.msgprint(
					_(
						"Row #{0}: Since 'Track Semi Finished Goods' is enabled, the BOM {1} cannot be used for Sub Assembly Items"
					).format(row.idx, row.bom_no)
				)
				continue

			bom_data = []

			track_semi_finished_goods = False

			get_sub_assembly_items(
				[item.production_item for item in sub_assembly_items_store],
				bin_details,
				row.bom_no,
				bom_data,
				row.planned_qty,
				self.company,
				warehouse=self.sub_assembly_warehouse,
				warehouses=mrp_scope_warehouses,
				skip_available_sub_assembly_item=self.skip_available_sub_assembly_item,
			)
			self.set_sub_assembly_items_based_on_level(row, bom_data, manufacturing_type)
			sub_assembly_items_store.extend(bom_data)

		if (
			not track_semi_finished_goods
			and not sub_assembly_items_store
			and self.skip_available_sub_assembly_item
		):
			message = (
				_(
					"As there are sufficient Sub Assembly Items, Work Order is not required for Warehouse {0}."
				).format(self.sub_assembly_warehouse)
				+ "<br><br>"
			)
			message += _(
				"If you still want to proceed, please disable 'Skip Available Sub Assembly Items' checkbox."
			)

			frappe.msgprint(message, title=_("Note"))

		if self.combine_sub_items:
			# Combine subassembly items
			sub_assembly_items_store = self.combine_subassembly_items(sub_assembly_items_store)

		for idx, row in enumerate(sub_assembly_items_store):
			row.idx = idx + 1
			self.append("sub_assembly_items", row)

		self.set_default_supplier_for_subcontracting_order()

	def set_sub_assembly_items_based_on_level(self, row, bom_data, manufacturing_type=None):
		"Modify bom_data, set additional details."
		is_group_warehouse = frappe.db.get_value("Warehouse", self.sub_assembly_warehouse, "is_group")

		for data in bom_data:
			data.qty = data.stock_qty
			data.production_plan_item = row.name
			data.schedule_date = row.planned_start_date
			data.type_of_manufacturing = manufacturing_type or (
				"Subcontract" if data.is_sub_contracted_item else "In House"
			)

			if not is_group_warehouse:
				data.fg_warehouse = self.sub_assembly_warehouse

			if not self.combine_sub_items:
				data.sales_order = row.sales_order
				data.sales_order_item = row.sales_order_item

	def set_default_supplier_for_subcontracting_order(self):
		items = [
			d.production_item for d in self.sub_assembly_items if d.type_of_manufacturing == "Subcontract"
		]

		if not items:
			return

		default_supplier = frappe._dict(
			frappe.get_all(
				"Item Default",
				fields=["parent", "default_supplier"],
				filters={"parent": ("in", items), "default_supplier": ("is", "set")},
				as_list=1,
			)
		)

		if not default_supplier:
			return

		for row in self.sub_assembly_items:
			if row.type_of_manufacturing != "Subcontract":
				continue

			row.supplier = default_supplier.get(row.production_item)

	def combine_subassembly_items(self, sub_assembly_items_store):
		"Aggregate if same: Item, Warehouse, Inhouse/Outhouse Manu.g, BOM No."
		key_wise_data = {}
		for row in sub_assembly_items_store:
			key = (
				row.get("production_item"),
				row.get("fg_warehouse"),
				row.get("bom_no"),
				row.get("type_of_manufacturing"),
			)
			if key not in key_wise_data:
				# intialise (item, wh, bom no, man.g type) wise dict
				key_wise_data[key] = row
				continue

			existing_row = key_wise_data[key]
			if existing_row:
				# if row with same (item, wh, bom no, man.g type) key, merge
				existing_row.qty += flt(row.qty)
				existing_row.stock_qty += flt(row.stock_qty)
				existing_row.bom_level = max(existing_row.bom_level, row.bom_level)
				continue
			else:
				# add row with key
				key_wise_data[key] = row

		sub_assembly_items_store = [
			key_wise_data[key] for key in key_wise_data
		]  # unpack into single level list
		return sub_assembly_items_store

	def all_items_completed(self):
		all_items_produced = all(flt(d.planned_qty) - flt(d.produced_qty) < 0.000001 for d in self.po_items)
		if not all_items_produced:
			return False

		wo_status = frappe.get_all(
			"Work Order",
			filters={
				"production_plan": self.name,
				"status": ("not in", ["Closed", "Stopped"]),
				"docstatus": 1,
			},
			fields="status",
			pluck="status",
		)
		all_work_orders_completed = all(s == "Completed" for s in wo_status)
		return all_work_orders_completed


def _get_existing_work_order_for_mrp_proposal(proposal):
	work_order_meta = frappe.get_meta("Work Order")
	if not work_order_meta.has_field("mrp_work_order_proposal_id"):
		return None

	return frappe.db.get_value(
		"Work Order",
		{
			"mrp_work_order_proposal_id": proposal.get("proposal_id"),
			"mrp_run_id": proposal.get("mrp_run_id"),
			"docstatus": ("<", 2),
		},
		"name",
	)


def _get_work_order_data_from_mrp_proposal(doc, proposal):
	from erpnext.manufacturing.doctype.work_order.work_order import get_default_warehouse

	default_warehouses = get_default_warehouse(doc.company)
	data = {
		"production_item": proposal.get("item_code"),
		"item_name": proposal.get("item_name"),
		"qty": flt(proposal.get("shortage_qty")),
		"bom_no": proposal.get("bom_no"),
		"description": proposal.get("description"),
		"stock_uom": proposal.get("stock_uom"),
		"company": doc.company,
		"source_warehouse": proposal.get("source_warehouse")
		or frappe.get_value("BOM", proposal.get("bom_no"), "default_source_warehouse"),
		"wip_warehouse": default_warehouses.get("wip_warehouse"),
		"fg_warehouse": proposal.get("warehouse") or default_warehouses.get("fg_warehouse"),
		"scrap_warehouse": default_warehouses.get("scrap_warehouse"),
		"warehouse": proposal.get("warehouse") or default_warehouses.get("fg_warehouse"),
		"use_multi_level_bom": 0,
		"production_plan": doc.name,
		"planned_start_date": proposal.get("planned_start_at"),
		"planned_end_date": proposal.get("planned_end_at"),
		"sales_order": proposal.get("sales_order"),
		"sales_order_item": proposal.get("sales_order_item"),
		"project": doc.project,
	}

	if _proposal_targets_root_production_plan_item(proposal):
		data["production_plan_item"] = proposal.get("production_plan_item")

	if frappe.get_meta("Work Order").has_field("mrp_work_order_proposal_id"):
		data["mrp_work_order_proposal_id"] = proposal.get("proposal_id")
		data["mrp_run_id"] = proposal.get("mrp_run_id")

	return data


def _proposal_targets_root_production_plan_item(proposal):
	if not proposal.get("production_plan_item"):
		return False

	production_plan_item = frappe.db.get_value(
		"Production Plan Item", proposal.get("production_plan_item"), "item_code"
	)
	return production_plan_item == proposal.get("item_code")


@frappe.whitelist()
def apply_mfg_pp_operation_mapping_fixture(
	production_plan="MFG-PP-2026-00001", commit=False
):
	"""Apply deterministic BOM Item operation mappings for the local MDOG test plan."""
	if production_plan and not frappe.db.exists("Production Plan", production_plan):
		frappe.throw(_("Production Plan {0} does not exist").format(production_plan))

	updated_rows = []
	missing_rows = []
	for bom_no, item_operation_map in MFG_PP_OPERATION_MAPPING_FIXTURE.items():
		if not frappe.db.exists("BOM", bom_no):
			missing_rows.append({"bom_no": bom_no, "reason": "Missing BOM"})
			continue

		for item_code, operation in item_operation_map.items():
			operation_row = frappe.db.get_value(
				"BOM Operation",
				{"parent": bom_no, "operation": operation},
				["idx", "name"],
				as_dict=1,
			)
			if not operation_row:
				missing_rows.append(
					{"bom_no": bom_no, "item_code": item_code, "operation": operation}
				)
				continue

			bom_items = frappe.get_all(
				"BOM Item",
				filters={"parent": bom_no, "item_code": item_code, "docstatus": ("<", 2)},
				fields=["name", "idx"],
			)
			if not bom_items:
				missing_rows.append(
					{"bom_no": bom_no, "item_code": item_code, "reason": "Missing BOM Item"}
				)
				continue

			for bom_item in bom_items:
				frappe.db.set_value(
					"BOM Item",
					bom_item.name,
					{"operation": operation, "operation_row_id": operation_row.idx},
					update_modified=False,
				)
				updated_rows.append(
					{
						"bom_no": bom_no,
						"bom_item": bom_item.name,
						"item_code": item_code,
						"operation": operation,
						"operation_row_id": operation_row.idx,
					}
				)

	if commit:
		frappe.db.commit()

	return {"updated": updated_rows, "missing": missing_rows}


@frappe.whitelist()
def download_raw_materials(doc, warehouses=None):
	if isinstance(doc, str):
		doc = frappe._dict(json.loads(doc))

	item_list = [
		[
			"Item Code",
			"Item Name",
			"Description",
			"Stock UOM",
			"Warehouse",
			"Required Qty as per BOM",
			"Projected Qty",
			"Available Qty In Hand",
			"Ordered Qty",
			"Planned Qty",
			"Reserved Qty for Production",
			"Safety Stock",
			"Required Qty",
		]
	]

	doc.warehouse = None
	frappe.flags.show_qty_in_stock_uom = 1
	items = get_items_for_material_requests(doc, warehouses=warehouses, get_parent_warehouse_data=True)

	duplicate_item_wh_list = frappe._dict()

	for d in items:
		key = (d.get("item_code"), d.get("warehouse"))
		if key in duplicate_item_wh_list:
			rm_data = duplicate_item_wh_list[key]
			rm_data[12] += d.get("quantity")
			continue

		rm_data = [
			d.get("item_code"),
			d.get("item_name"),
			d.get("description"),
			d.get("stock_uom"),
			d.get("warehouse"),
			d.get("required_bom_qty"),
			d.get("projected_qty"),
			d.get("actual_qty"),
			d.get("ordered_qty"),
			d.get("planned_qty"),
			d.get("reserved_qty_for_production"),
			d.get("safety_stock"),
			d.get("quantity"),
		]

		duplicate_item_wh_list[key] = rm_data
		item_list.append(rm_data)

		if not doc.get("for_warehouse"):
			row = {"item_code": d.get("item_code")}
			for bin_dict in get_bin_details(row, doc.company, all_warehouse=True):
				if d.get("warehouse") == bin_dict.get("warehouse"):
					continue

				item_list.append(
					[
						"",
						"",
						"",
						bin_dict.get("warehouse"),
						"",
						bin_dict.get("projected_qty", 0),
						bin_dict.get("actual_qty", 0),
						bin_dict.get("ordered_qty", 0),
						bin_dict.get("reserved_qty_for_production", 0),
					]
				)

	build_csv_response(item_list, doc.name)


def get_exploded_items(item_details, company, bom_no, include_non_stock_items, planned_qty=1, doc=None):
	bei = frappe.qb.DocType("BOM Explosion Item")
	bom = frappe.qb.DocType("BOM")
	item = frappe.qb.DocType("Item")
	item_default = frappe.qb.DocType("Item Default")
	item_uom = frappe.qb.DocType("UOM Conversion Detail")

	data = (
		frappe.qb.from_(bei)
		.join(bom)
		.on(bom.name == bei.parent)
		.join(item)
		.on(item.name == bei.item_code)
		.left_join(item_default)
		.on((item_default.parent == item.name) & (item_default.company == company))
		.left_join(item_uom)
		.on((item.name == item_uom.parent) & (item_uom.uom == item.purchase_uom))
		.select(
			(IfNull(Sum(bei.stock_qty / IfNull(bom.quantity, 1)), 0) * planned_qty).as_("qty"),
			item.item_name,
			item.name.as_("item_code"),
			bei.description,
			bei.stock_uom,
			item.min_order_qty,
			bei.source_warehouse,
			item.default_material_request_type,
			item.min_order_qty,
			item_default.default_warehouse,
			item.purchase_uom,
			item_uom.conversion_factor,
			item.safety_stock,
			bom.item.as_("main_bom_item"),
		)
		.where(
			(bei.docstatus < 2)
			& (bei.is_sub_assembly_item == 0)
			& (bom.name == bom_no)
			& (item.is_stock_item.isin([0, 1]) if include_non_stock_items else item.is_stock_item == 1)
		)
		.groupby(
			bei.item_code,
			item.name,
			item.item_name,
			bei.description,
			bei.stock_uom,
			item.min_order_qty,
			bei.source_warehouse,
			item.default_material_request_type,
			item_default.default_warehouse,
			item.purchase_uom,
			item_uom.conversion_factor,
			item.safety_stock,
			bom.item,
		)
	).run(as_dict=True)

	for d in data:
		if not d.conversion_factor and d.purchase_uom:
			d.conversion_factor = get_uom_conversion_factor(d.item_code, d.purchase_uom)
		item_details.setdefault(d.get("item_code"), d)

	return item_details


def get_uom_conversion_factor(item_code, uom):
	return frappe.db.get_value(
		"UOM Conversion Detail", {"parent": item_code, "uom": uom}, "conversion_factor"
	)


def get_subitems(
	doc,
	data,
	item_details,
	bom_no,
	company,
	include_non_stock_items,
	include_subcontracted_items,
	parent_qty,
	planned_qty=1,
):
	bom_item = frappe.qb.DocType("BOM Item")
	bom = frappe.qb.DocType("BOM")
	item = frappe.qb.DocType("Item")
	item_default = frappe.qb.DocType("Item Default")
	item_uom = frappe.qb.DocType("UOM Conversion Detail")

	items = (
		frappe.qb.from_(bom_item)
		.join(bom)
		.on(bom.name == bom_item.parent)
		.join(item)
		.on(bom_item.item_code == item.name)
		.left_join(item_default)
		.on((item.name == item_default.parent) & (item_default.company == company))
		.left_join(item_uom)
		.on((item.name == item_uom.parent) & (item_uom.uom == item.purchase_uom))
		.select(
			bom_item.item_code,
			item.default_material_request_type,
			item.item_name,
			IfNull(parent_qty * Sum(bom_item.stock_qty / IfNull(bom.quantity, 1)) * planned_qty, 0).as_(
				"qty"
			),
			item.is_sub_contracted_item.as_("is_sub_contracted"),
			bom_item.source_warehouse,
			item.default_bom.as_("default_bom"),
			bom_item.description.as_("description"),
			bom_item.stock_uom.as_("stock_uom"),
			item.min_order_qty.as_("min_order_qty"),
			item.safety_stock.as_("safety_stock"),
			item_default.default_warehouse,
			item.purchase_uom,
			item_uom.conversion_factor,
			bom.item.as_("main_bom_item"),
			bom_item.is_phantom_item,
		)
		.where(
			(bom.name == bom_no)
			& (bom_item.is_sub_assembly_item == 0)
			& (bom_item.docstatus < 2)
			& (
				(item.is_stock_item.isin([0, 1]) if include_non_stock_items else item.is_stock_item == 1)
				| (bom_item.is_phantom_item == 1)
			)
		)
		.groupby(
			bom_item.item_code,
			item.default_material_request_type,
			item.item_name,
			item.is_sub_contracted_item,
			bom_item.source_warehouse,
			item.default_bom,
			bom_item.description,
			bom_item.stock_uom,
			item.min_order_qty,
			item.safety_stock,
			item_default.default_warehouse,
			item.purchase_uom,
			item_uom.conversion_factor,
			bom.item,
			bom_item.is_phantom_item,
			bom_item.idx,
		)
		.orderby(bom_item.item_code)
	).run(as_dict=True)

	for d in items:
		if not data.get("include_exploded_items") or not d.default_bom:
			if d.item_code in item_details:
				item_details[d.item_code].qty = item_details[d.item_code].qty + d.qty
			else:
				if not d.conversion_factor and d.purchase_uom:
					d.conversion_factor = get_uom_conversion_factor(d.item_code, d.purchase_uom)

				item_details[d.item_code] = d

		if d.is_phantom_item or (data.get("include_exploded_items") and d.default_bom):
			if (
				(d.default_material_request_type in ["Manufacture", "Purchase"] and not d.is_sub_contracted)
				or (d.is_sub_contracted and include_subcontracted_items)
				or d.is_phantom_item
			):
				if d.qty > 0:
					get_subitems(
						doc,
						data,
						item_details,
						d.default_bom,
						company,
						include_non_stock_items,
						include_subcontracted_items,
						d.qty,
					)
	return {key: value for key, value in item_details.items() if not value.get("is_phantom_item")}


def build_operation_schedule_for_planning(
	company, bom_no, planned_qty, planned_start_at=None, use_multi_level_bom=None, finish_at=None
):
	"""Build deterministic operation windows without creating Work Orders or Job Cards."""
	if not bom_no:
		start_at = get_datetime(finish_at or planned_start_at or now_datetime())
		return frappe._dict(
			{
				"bom_no": bom_no,
				"start_at": start_at,
				"end_at": start_at,
				"operations": [],
				"by_row_id": {},
				"by_operation": {},
			}
		)

	start_at = get_datetime(planned_start_at or now_datetime())
	operations = _get_bom_operations_for_planning(bom_no, planned_qty)
	scheduled_operations = _schedule_planning_operations(operations, start_at)

	if finish_at and scheduled_operations:
		duration = get_datetime(scheduled_operations[-1].planned_end_time) - get_datetime(
			scheduled_operations[0].planned_start_time
		)
		start_at = get_datetime(finish_at) - duration
		scheduled_operations = _schedule_planning_operations(operations, start_at)
	elif finish_at and not scheduled_operations:
		start_at = get_datetime(finish_at)

	end_at = (
		get_datetime(scheduled_operations[-1].planned_end_time) if scheduled_operations else start_at
	)
	by_row_id = {
		cint(operation.idx): operation for operation in scheduled_operations if operation.get("idx")
	}
	by_operation = {}
	for operation in scheduled_operations:
		if operation.get("operation") and operation.operation not in by_operation:
			by_operation[operation.operation] = operation

	return frappe._dict(
		{
			"bom_no": bom_no,
			"start_at": start_at,
			"end_at": end_at,
			"operations": scheduled_operations,
			"by_row_id": by_row_id,
			"by_operation": by_operation,
		}
	)


def _get_bom_operations_for_planning(bom_no, planned_qty):
	if not frappe.get_cached_value("BOM", bom_no, "with_operations"):
		return []

	bom_qty = flt(frappe.get_cached_value("BOM", bom_no, "quantity")) or 1.0
	operations = frappe.get_all(
		"BOM Operation",
		filters={"parent": bom_no},
		fields=[
			"name",
			"idx",
			"operation",
			"description",
			"sequence_id",
			"time_in_mins",
			"fixed_time",
			"bom_no",
			"finished_good",
			"workstation",
			"workstation_type",
			"supplier",
			"is_subcontracted",
			"source_warehouse",
			"wip_warehouse",
			"fg_warehouse",
		],
		order_by="idx asc",
	)

	scaled_operations = []
	for operation in operations:
		operation = frappe._dict(operation)
		if not operation.fixed_time:
			operation.time_in_mins = flt(operation.time_in_mins) * flt(planned_qty) / bom_qty
		scaled_operations.append(operation)

	return scaled_operations


def _schedule_planning_operations(operations, planned_start_at):
	scheduled_operations = []
	mins_between_operations = get_mins_between_operations()

	for idx, operation in enumerate(copy.deepcopy(operations)):
		if idx == 0:
			operation.planned_start_time = get_datetime(planned_start_at)
		elif scheduled_operations[idx - 1].get("sequence_id"):
			previous_operation = scheduled_operations[idx - 1]
			if previous_operation.sequence_id == operation.get("sequence_id"):
				operation.planned_start_time = previous_operation.planned_start_time
			else:
				previous_sequence_operations = sorted(
					[
						row
						for row in scheduled_operations
						if row.get("sequence_id") == previous_operation.sequence_id
					],
					key=lambda row: get_datetime(row.planned_end_time),
				)
				operation.planned_start_time = (
					get_datetime(previous_sequence_operations[-1].planned_end_time)
					+ mins_between_operations
				)
		else:
			operation.planned_start_time = (
				get_datetime(scheduled_operations[idx - 1].planned_end_time)
				+ mins_between_operations
			)

		operation.planned_end_time = get_datetime(operation.planned_start_time) + relativedelta(
			minutes=flt(operation.time_in_mins)
		)
		scheduled_operations.append(operation)

	return scheduled_operations


def get_operation_phased_material_request_items(
	doc,
	po_items,
	company,
	include_safety_stock,
	warehouses=None,
):
	events = []
	schedule_cache = {}

	for data in po_items:
		data = frappe._dict(data)
		if not data.get("include_exploded_items") and doc.get("sub_assembly_items"):
			data["include_exploded_items"] = 1

		events.extend(
			generate_requirement_events_for_production_plan_item(
				doc,
				data,
				company,
				schedule_cache=schedule_cache,
			)
		)

	if include_safety_stock:
		events = _add_safety_stock_requirement_events(events)

	events = _net_requirement_events(events, company, doc)
	return _group_requirement_events_into_mr_items(doc, events, company)


def get_mrp_gantt_data_for_production_plan(doc):
	if hasattr(doc, "as_dict"):
		doc = frappe._dict(doc.as_dict())
	else:
		doc = frappe._dict(doc)
	tasks = []
	warnings = []
	seen_task_ids = set()
	work_order_task_ids = {}
	work_order_tasks = []
	operation_tasks_by_proposal = defaultdict(list)
	material_tasks_by_operation = defaultdict(list)
	material_tasks_by_work_order = defaultdict(list)
	material_tasks = []
	work_order_proposal_ids_by_bom_context = {}
	operation_proposal_ids_by_context = {}

	work_order_rows = list(doc.get("mrp_work_order_proposals") or [])
	operation_rows = list(doc.get("mrp_operation_proposals") or [])
	material_rows = _get_mrp_gantt_material_rows(doc)
	mrp_run_id = _get_mrp_gantt_run_id(work_order_rows, operation_rows)

	for row in work_order_rows:
		row = frappe._dict(row)
		task = _make_work_order_gantt_task(row, seen_task_ids, warnings)
		if task:
			work_order_tasks.append(task)
			work_order_task_ids[row.get("proposal_id")] = task.id
			work_order_proposal_ids_by_bom_context[_get_mrp_gantt_work_order_context_key(row)] = row.get(
				"proposal_id"
			)

	operation_rows_by_proposal = defaultdict(list)
	for row in operation_rows:
		row = frappe._dict(row)
		operation_rows_by_proposal[row.get("work_order_proposal_id")].append(row)
		operation_proposal_ids_by_context[_get_mrp_gantt_operation_context_key(row)] = row.get(
			"proposal_id"
		)

	for work_order_proposal_id, rows in operation_rows_by_proposal.items():
		previous_task_id = None
		for row in sorted(
			rows,
			key=lambda item: (
				cint(item.get("sequence_id")),
				cint(item.get("operation_row_id")),
				get_datetime(item.get("planned_start_at") or now_datetime()),
			),
		):
			task = _make_operation_gantt_task(
				row,
				seen_task_ids,
				warnings,
				previous_task_id=previous_task_id,
				work_order_task_id=work_order_task_ids.get(work_order_proposal_id),
			)
			if task:
				operation_tasks_by_proposal[work_order_proposal_id].append(task)
				previous_task_id = task.id

	for index, row in enumerate(material_rows):
		row = frappe._dict(row)
		work_order_proposal_id = work_order_proposal_ids_by_bom_context.get(
			_get_mrp_gantt_material_context_key(row)
		)
		operation_proposal_id = operation_proposal_ids_by_context.get(
			_get_mrp_gantt_operation_context_key(row, work_order_proposal_id=work_order_proposal_id)
		)
		task = _make_material_gantt_task(
			row,
			index,
			seen_task_ids,
			warnings,
			work_order_proposal_id=work_order_proposal_id,
			operation_proposal_id=operation_proposal_id,
		)
		if task:
			if operation_proposal_id:
				material_tasks_by_operation[operation_proposal_id].append(task)
			elif work_order_proposal_id:
				material_tasks_by_work_order[work_order_proposal_id].append(task)
			else:
				material_tasks.append(task)

	tasks = _order_mrp_gantt_tasks(
		work_order_tasks,
		operation_tasks_by_proposal,
		material_tasks_by_operation,
		material_tasks_by_work_order,
		material_tasks,
	)
	range_start = min((_format_mrp_gantt_datetime(task.start) for task in tasks), default=None)
	range_end = max((_format_mrp_gantt_datetime(task.end) for task in tasks), default=None)

	return frappe._dict(
		{
			"production_plan": doc.get("name"),
			"mrp_run_id": mrp_run_id,
			"generated_at": _format_mrp_gantt_datetime(now_datetime()),
			"range": {"start": range_start, "end": range_end},
			"summary": {
				"work_order_tasks": len([task for task in tasks if task.type == "work_order"]),
				"operation_tasks": len([task for task in tasks if task.type == "operation"]),
				"material_tasks": len([task for task in tasks if task.type == "material"]),
				"total_tasks": len(tasks),
			},
			"tasks": tasks,
			"legend": _get_mrp_gantt_legend(),
			"warnings": warnings,
		}
	)


def _make_work_order_gantt_task(row, seen_task_ids, warnings):
	start_at = row.get("planned_start_at")
	end_at = row.get("planned_end_at")
	if not _has_valid_mrp_gantt_dates(start_at, end_at):
		_add_mrp_gantt_missing_date_warning(warnings, "Work Order Proposal", row)
		return None

	task_id = _get_unique_mrp_gantt_task_id(
		seen_task_ids, "wo", row.get("proposal_id"), row.get("name"), row.get("item_code")
	)
	quantity = flt(row.get("shortage_qty")) or flt(row.get("planned_qty")) or flt(row.get("required_qty"))
	return frappe._dict(
		{
			"id": task_id,
			"name": _get_mrp_gantt_task_name(row.get("item_code"), quantity),
			"start": _format_mrp_gantt_datetime(start_at),
			"end": _format_mrp_gantt_datetime(end_at),
			"progress": 0,
			"dependencies": "",
			"custom_class": _get_mrp_gantt_task_class("work_order", row),
			"type": "work_order",
			"source_doctype": "Production Plan Work Order Proposal",
			"source_name": row.get("name"),
			"source_id": row.get("proposal_id"),
				"status": row.get("proposal_status"),
				"coverage_status": row.get("coverage_status"),
				"schedule_confidence": row.get("schedule_confidence"),
				"schedule_timing_status": row.get("schedule_timing_status"),
				"late_release_reason": row.get("late_release_reason"),
				"sort_order": 10 + cint(row.get("bom_level")),
				"meta": {
					"item_code": row.get("item_code"),
					"bom_no": row.get("bom_no"),
				"quantity": quantity,
				"planned_qty": flt(row.get("planned_qty")),
				"required_qty": flt(row.get("required_qty")),
				"allocated_qty": flt(row.get("allocated_qty")),
				"shortage_qty": flt(row.get("shortage_qty")),
				"late_supply_qty": flt(row.get("late_supply_qty")),
					"warehouse": row.get("warehouse"),
					"required_at": _format_mrp_gantt_datetime(row.get("required_at")),
					**_get_mrp_schedule_metadata(row),
					"parent_item_code": row.get("parent_item_code"),
					"parent_bom_no": row.get("parent_bom_no"),
					"parent_operation": row.get("parent_operation"),
				"created_work_order": row.get("created_work_order"),
				"bom_path": row.get("bom_path"),
			},
		}
	)


def _make_operation_gantt_task(
	row, seen_task_ids, warnings, previous_task_id=None, work_order_task_id=None
):
	start_at = row.get("planned_start_at")
	end_at = row.get("planned_end_at")
	if not _has_valid_mrp_gantt_dates(start_at, end_at):
		_add_mrp_gantt_missing_date_warning(warnings, "Operation Proposal", row)
		return None

	task_id = _get_unique_mrp_gantt_task_id(
		seen_task_ids, "op", row.get("proposal_id"), row.get("name"), row.get("operation")
	)
	dependencies = previous_task_id or work_order_task_id or ""
	return frappe._dict(
		{
			"id": task_id,
			"name": " / ".join(filter(None, [row.get("item_code"), row.get("operation")])) or task_id,
			"start": _format_mrp_gantt_datetime(start_at),
			"end": _format_mrp_gantt_datetime(end_at),
			"progress": 0,
			"dependencies": dependencies,
			"parent_id": work_order_task_id,
			"custom_class": _get_mrp_gantt_task_class("operation", row),
			"type": "operation",
			"source_doctype": "Production Plan Operation Proposal",
			"source_name": row.get("name"),
			"source_id": row.get("proposal_id"),
				"status": row.get("schedule_status"),
				"coverage_status": None,
				"schedule_confidence": row.get("schedule_confidence"),
				"schedule_timing_status": row.get("schedule_timing_status"),
				"late_release_reason": row.get("late_release_reason"),
				"sort_order": 50 + cint(row.get("sequence_id")),
				"meta": {
					"item_code": row.get("item_code"),
					"bom_no": row.get("bom_no"),
				"operation": row.get("operation"),
				"operation_row_id": row.get("operation_row_id"),
				"sequence_id": row.get("sequence_id"),
				"workstation_type": row.get("workstation_type"),
				"workstation": row.get("workstation"),
					"supplier": row.get("supplier"),
					"duration_minutes": flt(row.get("duration_minutes")),
					"work_order_proposal_id": row.get("work_order_proposal_id"),
					**_get_mrp_schedule_metadata(row),
				},
			}
		)


def _order_mrp_gantt_tasks(
	work_order_tasks,
	operation_tasks_by_proposal,
	material_tasks_by_operation,
	material_tasks_by_work_order,
	material_tasks,
):
	tasks = []
	linked_work_order_proposal_ids = set()
	linked_operation_proposal_ids = set()

	for work_order_task in sorted(work_order_tasks, key=_get_mrp_gantt_task_sort_key):
		tasks.append(work_order_task)
		work_order_proposal_id = work_order_task.get("source_id")
		linked_work_order_proposal_ids.add(work_order_proposal_id)
		operation_tasks = sorted(
			operation_tasks_by_proposal.get(work_order_proposal_id) or [],
			key=_get_mrp_gantt_operation_task_sort_key,
		)
		for operation_task in operation_tasks:
			tasks.append(operation_task)
			linked_operation_proposal_ids.add(operation_task.get("source_id"))
			tasks.extend(
				sorted(
					material_tasks_by_operation.get(operation_task.get("source_id")) or [],
					key=_get_mrp_gantt_material_task_sort_key,
				)
			)

		tasks.extend(
			sorted(
				material_tasks_by_work_order.get(work_order_proposal_id) or [],
				key=_get_mrp_gantt_material_task_sort_key,
			)
		)

	for work_order_proposal_id, operation_tasks in sorted(
		operation_tasks_by_proposal.items(), key=lambda item: str(item[0] or "")
	):
		if work_order_proposal_id in linked_work_order_proposal_ids:
			continue
		for operation_task in sorted(operation_tasks, key=_get_mrp_gantt_operation_task_sort_key):
			tasks.append(operation_task)
			linked_operation_proposal_ids.add(operation_task.get("source_id"))
			tasks.extend(
				sorted(
					material_tasks_by_operation.get(operation_task.get("source_id")) or [],
					key=_get_mrp_gantt_material_task_sort_key,
				)
			)

	for operation_proposal_id, operation_material_tasks in sorted(
		material_tasks_by_operation.items(), key=lambda item: str(item[0] or "")
	):
		if operation_proposal_id in linked_operation_proposal_ids:
			continue
		tasks.extend(sorted(operation_material_tasks, key=_get_mrp_gantt_material_task_sort_key))

	for work_order_proposal_id, work_order_material_tasks in sorted(
		material_tasks_by_work_order.items(), key=lambda item: str(item[0] or "")
	):
		if work_order_proposal_id in linked_work_order_proposal_ids:
			continue
		tasks.extend(sorted(work_order_material_tasks, key=_get_mrp_gantt_material_task_sort_key))

	tasks.extend(sorted(material_tasks, key=_get_mrp_gantt_task_sort_key))
	return tasks


def _get_mrp_gantt_task_sort_key(task):
	return (get_datetime(task.start), task.get("sort_order", 0), task.id)


def _get_mrp_gantt_operation_task_sort_key(task):
	meta = task.get("meta") or {}
	return (
		cint(meta.get("sequence_id")),
		cint(meta.get("operation_row_id")),
		get_datetime(task.start),
		task.id,
	)


def _get_mrp_gantt_work_order_context_key(row):
	return (row.get("bom_path"), row.get("bom_no"), row.get("item_code"))


def _get_mrp_gantt_material_context_key(row):
	return (
		_get_mrp_gantt_material_parent_bom_path(row.get("bom_path")),
		row.get("bom_no"),
		row.get("parent_item_code") or row.get("main_item_code"),
	)


def _get_mrp_gantt_material_parent_bom_path(bom_path):
	if not bom_path or "/" not in bom_path:
		return bom_path
	return bom_path.rsplit("/", 1)[0]


def _get_mrp_gantt_operation_context_key(row, work_order_proposal_id=None):
	return (
		work_order_proposal_id or row.get("work_order_proposal_id"),
		cint(row.get("operation_row_id")),
		row.get("operation"),
	)


def _get_mrp_gantt_material_task_sort_key(task):
	meta = task.get("meta") or {}
	return (
		get_datetime(meta.get("required_at") or task.end),
		meta.get("item_code") or "",
		task.id,
	)


def _make_material_gantt_task(
	row,
	index,
	seen_task_ids,
	warnings,
	work_order_proposal_id=None,
	operation_proposal_id=None,
):
	required_at = row.get("required_at")
	if not required_at:
		_add_mrp_gantt_missing_date_warning(warnings, "Material Requirement", row)
		return None

	end_at = get_datetime(required_at)
	lead_time = _get_mrp_gantt_material_lead_time(row)
	start_at = _get_mrp_gantt_material_start_at(end_at, lead_time)
	task_id = _get_unique_mrp_gantt_task_id(
		seen_task_ids,
		"rm",
		row.get("name"),
		row.get("mr_item_reference"),
		row.get("item_code"),
		row.get("required_at"),
		row.get("bom_path"),
		index,
	)
	quantity = flt(row.get("shortage_qty"))
	if not quantity:
		quantity = flt(row.get("quantity")) or flt(row.get("required_qty")) or flt(
			row.get("required_bom_qty")
		)

	return frappe._dict(
		{
			"id": task_id,
			"name": _get_mrp_gantt_task_name(row.get("item_code"), quantity),
			"start": _format_mrp_gantt_datetime(start_at),
			"end": _format_mrp_gantt_datetime(end_at),
			"progress": 0,
			"dependencies": "",
			"parent_id": operation_proposal_id or work_order_proposal_id,
			"custom_class": _get_mrp_gantt_task_class("material", row),
			"type": "material",
			"source_doctype": row.get("doctype") or "Production Plan Material Requirement Event",
			"source_name": row.get("name"),
			"source_id": row.get("mr_item_reference") or row.get("name"),
				"status": row.get("material_request_type"),
				"coverage_status": _get_mrp_material_coverage_status(row),
				"schedule_confidence": row.get("schedule_confidence"),
				"schedule_timing_status": row.get("schedule_timing_status"),
				"late_release_reason": row.get("late_release_reason"),
				"sort_order": 90 + cint(row.get("bom_level")),
				"meta": {
					"item_code": row.get("item_code"),
					"quantity": quantity,
				"required_qty": flt(row.get("required_qty") or row.get("required_bom_qty")),
				"allocated_qty": flt(row.get("allocated_qty")),
				"shortage_qty": flt(row.get("shortage_qty") or row.get("quantity")),
				"late_supply_qty": flt(row.get("late_supply_qty")),
					"warehouse": row.get("warehouse"),
					"source_warehouse": row.get("source_warehouse"),
					"required_at": _format_mrp_gantt_datetime(required_at),
					"release_at": _format_mrp_gantt_datetime(row.get("release_at")),
					"release_date": _format_mrp_gantt_date(start_at) if lead_time.days else str(row.get("release_date") or ""),
					"procurement_start_at": _format_mrp_gantt_datetime(start_at),
					"lead_time_days": lead_time.days,
				"lead_time_source": lead_time.source,
				"purchase_time_days": lead_time.purchase_time,
				"buffer_time_days": lead_time.buffer_time,
				"material_request_type": row.get("material_request_type"),
				"parent_item_code": row.get("parent_item_code"),
				"bom_no": row.get("bom_no"),
				"bom_path": row.get("bom_path"),
				"operation": row.get("operation"),
				"operation_row_id": row.get("operation_row_id"),
					"work_order_proposal_id": work_order_proposal_id,
					"operation_proposal_id": operation_proposal_id,
					"fallback_reason": row.get("fallback_reason"),
					**_get_mrp_schedule_metadata(row),
				},
			}
		)


def _get_mrp_gantt_material_start_at(required_at, lead_time):
	if lead_time.days > 0:
		return required_at - relativedelta(days=lead_time.days)
	return required_at - relativedelta(minutes=30)


def _get_mrp_gantt_material_lead_time(row):
	if row.get("material_request_type") != "Purchase":
		return frappe._dict(
			{
				"days": 0,
				"source": "No Lead Time",
				"purchase_time": 0,
				"buffer_time": 0,
			}
		)

	item_code = row.get("item_code")
	if not item_code:
		return frappe._dict(
			{
				"days": 0,
				"source": "No Lead Time",
				"purchase_time": 0,
				"buffer_time": 0,
			}
		)

	lead_time = frappe.db.get_value(
		"Item Lead Time", item_code, ["purchase_time", "buffer_time"], as_dict=True
	)
	if not lead_time:
		return frappe._dict(
			{
				"days": 0,
				"source": "No Lead Time",
				"purchase_time": 0,
				"buffer_time": 0,
			}
		)

	purchase_time = flt(lead_time.get("purchase_time"))
	buffer_time = flt(lead_time.get("buffer_time"))
	return frappe._dict(
		{
			"days": purchase_time + buffer_time,
			"source": "Item Lead Time",
			"purchase_time": purchase_time,
			"buffer_time": buffer_time,
		}
	)


def _get_mrp_gantt_material_rows(doc):
	if doc.get("material_requirement_events"):
		return list(doc.get("material_requirement_events") or [])

	rows = []
	for mr_item in doc.get("mr_items") or []:
		mr_item = frappe._dict(mr_item)
		if mr_item.get("requirement_event_trace"):
			for event in parse_json(mr_item.requirement_event_trace) or []:
				event = frappe._dict(event)
				event.mr_item_reference = mr_item.get("name")
				event.doctype = "Production Plan Material Requirement Event"
				rows.append(event)
		else:
			mr_item.doctype = "Material Request Plan Item"
			rows.append(mr_item)

	return rows


def _get_mrp_gantt_run_id(work_order_rows, operation_rows):
	for row in list(work_order_rows or []) + list(operation_rows or []):
		if row.get("mrp_run_id"):
			return row.get("mrp_run_id")
	return None


def _has_valid_mrp_gantt_dates(start_at, end_at):
	if not start_at or not end_at:
		return False
	return get_datetime(start_at) <= get_datetime(end_at)


def _format_mrp_gantt_datetime(value):
	if not value:
		return None
	return get_datetime(value).strftime("%Y-%m-%d %H:%M:%S")


def _format_mrp_gantt_date(value):
	if not value:
		return None
	return str(getdate(value))


def _get_unique_mrp_gantt_task_id(seen_task_ids, prefix, *parts):
	key = "|".join(str(part or "") for part in parts)
	base = f"{prefix}:{hashlib.sha1(key.encode('utf-8')).hexdigest()[:16]}"
	task_id = base
	counter = 2
	while task_id in seen_task_ids:
		task_id = f"{base}:{counter}"
		counter += 1

	seen_task_ids.add(task_id)
	return task_id


def _get_mrp_gantt_task_name(item_code, quantity=None):
	if quantity:
		return f"{item_code} x {flt(quantity)}"
	return item_code or _("Untitled")


def _get_mrp_gantt_task_class(task_type, row):
	classes = [f"mrp-gantt-{frappe.scrub(task_type).replace('_', '-')}"]
	coverage_status = row.get("coverage_status")
	if task_type == "material" and not coverage_status:
		coverage_status = _get_mrp_material_coverage_status(row)

	for value, prefix in [
		(row.get("proposal_status") or row.get("schedule_status"), "status"),
		(coverage_status, "coverage"),
		(row.get("schedule_confidence"), "confidence"),
	]:
		if value:
			classes.append(f"{prefix}-{frappe.scrub(value).replace('_', '-')}")

	return " ".join(classes)


def _get_mrp_material_coverage_status(row):
	shortage_qty = flt(row.get("shortage_qty") or row.get("quantity"))
	if shortage_qty <= 0:
		return "Covered"
	if flt(row.get("late_supply_qty")) >= shortage_qty:
		return "Late Supply"
	return "Shortage"


def _add_mrp_gantt_missing_date_warning(warnings, row_type, row):
	warnings.append(
		{
			"type": "missing_dates",
			"row_type": row_type,
			"source_name": row.get("name"),
			"item_code": row.get("item_code"),
			"message": _("{0} row for item {1} has missing or invalid dates.").format(
				row_type, row.get("item_code") or row.get("operation") or row.get("name")
			),
		}
	)


def _get_mrp_gantt_legend():
	return [
		{"key": "work_order", "label": _("Work Order Proposal"), "class": "mrp-gantt-work-order"},
		{"key": "operation", "label": _("Operation Proposal"), "class": "mrp-gantt-operation"},
		{"key": "material", "label": _("Raw Material Requirement"), "class": "mrp-gantt-material"},
		{"key": "shortage", "label": _("Shortage"), "class": "coverage-shortage"},
		{"key": "covered", "label": _("Covered"), "class": "coverage-covered"},
		{"key": "late_supply", "label": _("Late Supply"), "class": "coverage-late-supply"},
		{"key": "converted", "label": _("Converted"), "class": "status-converted"},
		{"key": "exact_operation", "label": _("Exact Operation"), "class": "confidence-exact-operation"},
		{
			"key": "conservative",
			"label": _("Conservative BOM Node Start"),
			"class": "confidence-bom-node-start-conservative",
		},
		]


def _normalise_mrp_due_datetime(value):
	if not value:
		return None, 0

	if isinstance(value, datetime_cls):
		return get_datetime(value), 0

	is_date_only = isinstance(value, date_cls)
	if isinstance(value, str):
		value_text = value.strip()
		is_date_only = len(value_text) <= 10 and ":" not in value_text

	due_at = get_datetime(value)
	if is_date_only:
		due_at = datetime_cls.combine(getdate(value), time(23, 59, 59))

	return due_at, cint(is_date_only)


def _normalise_mrp_start_datetime(value):
	if not value:
		return None
	return get_datetime(value)


def _get_mrp_sales_order_item_anchor(data):
	sales_order_item = data.get("sales_order_item")
	if not sales_order_item or not frappe.db.exists("Sales Order Item", sales_order_item):
		return None

	so_item = frappe.db.get_value(
		"Sales Order Item", sales_order_item, ["parent", "delivery_date"], as_dict=True
	)
	if not so_item or not so_item.delivery_date:
		return None

	due_at, normalised = _normalise_mrp_due_datetime(so_item.delivery_date)
	return frappe._dict(
		{
			"due_at": due_at,
			"source": "Sales Order Item.delivery_date",
			"normalised_from_date": normalised,
			"sales_order": data.get("sales_order") or so_item.parent,
		}
	)


def _get_mrp_sales_order_anchor(data):
	sales_order = data.get("sales_order")
	if not sales_order or not frappe.db.exists("Sales Order", sales_order):
		return None

	delivery_date = frappe.db.get_value("Sales Order", sales_order, "delivery_date")
	if not delivery_date:
		return None

	due_at, normalised = _normalise_mrp_due_datetime(delivery_date)
	return frappe._dict(
		{
			"due_at": due_at,
			"source": "Sales Order.delivery_date",
			"normalised_from_date": normalised,
			"sales_order": sales_order,
		}
	)


def _get_mrp_material_request_anchor(data):
	material_request_item = data.get("material_request_item")
	if not material_request_item or not frappe.db.exists("Material Request Item", material_request_item):
		return None

	mr_item_meta = frappe.get_meta("Material Request Item")
	fields = ["parent"]
	for field in ("required_at", "schedule_date", "required_by"):
		if mr_item_meta.has_field(field):
			fields.append(field)

	mr_item = frappe.db.get_value("Material Request Item", material_request_item, fields, as_dict=True)
	if not mr_item:
		return None

	for field in ("required_at", "schedule_date", "required_by"):
		if mr_item.get(field):
			due_at, normalised = _normalise_mrp_due_datetime(mr_item.get(field))
			return frappe._dict(
				{
					"due_at": due_at,
					"source": f"Material Request Item.{field}",
					"normalised_from_date": normalised,
				}
			)

	return None


def _get_mrp_doc_datetime(doc, *fields):
	for field in fields:
		if doc.get(field):
			return get_datetime(doc.get(field))
	return None


def _get_mrp_sales_order_transaction_at(sales_order):
	if not sales_order or not frappe.db.exists("Sales Order", sales_order):
		return None
	transaction_date = frappe.db.get_value("Sales Order", sales_order, "transaction_date")
	if not transaction_date:
		return None
	return datetime_cls.combine(getdate(transaction_date), time.min)


def _get_mrp_allowed_start_at(doc, data, sales_order=None):
	candidates = [now_datetime()]

	for value in (
		data.get("earliest_start_at"),
		data.get("planned_start_date"),
		_get_mrp_doc_datetime(doc, "creation"),
		_get_mrp_doc_datetime(doc, "posting_date"),
		_get_mrp_sales_order_transaction_at(sales_order or data.get("sales_order")),
	):
		if value:
			candidates.append(get_datetime(value))

	return max(candidates) if candidates else None


def _resolve_mrp_demand_anchor(doc, data, parent_required_at=None, parent_anchor=None):
	planned_start_at = _normalise_mrp_start_datetime(data.get("planned_start_date")) or get_datetime(
		parent_required_at or now_datetime()
	)

	if parent_required_at:
		return frappe._dict(
			{
				"anchor_type": MRP_ANCHOR_BACKWARD_FROM_DUE_DATE,
				"due_at": get_datetime(parent_required_at),
				"planned_start_at": planned_start_at,
				"schedule_anchor_at": get_datetime(parent_required_at),
				"schedule_anchor_source": MRP_ANCHOR_PARENT_REQUIREMENT,
				"schedule_anchor_confidence": MRP_ANCHOR_CONFIDENCE_EXACT_DUE_DATE,
				"normalised_from_date": 0,
				"earliest_start_at": parent_anchor.get("earliest_start_at") if parent_anchor else None,
				"fallback_reason": "",
			}
		)

	for resolver in (
		_get_mrp_sales_order_item_anchor,
		_get_mrp_sales_order_anchor,
		_get_mrp_material_request_anchor,
	):
		resolved = resolver(data)
		if resolved and resolved.get("due_at"):
			sales_order = resolved.get("sales_order") or data.get("sales_order")
			return frappe._dict(
				{
					"anchor_type": MRP_ANCHOR_BACKWARD_FROM_DUE_DATE,
					"due_at": get_datetime(resolved.due_at),
					"planned_start_at": planned_start_at,
					"schedule_anchor_at": get_datetime(resolved.due_at),
					"schedule_anchor_source": resolved.source,
					"schedule_anchor_confidence": MRP_ANCHOR_CONFIDENCE_EXACT_DUE_DATE,
					"normalised_from_date": cint(resolved.get("normalised_from_date")),
					"earliest_start_at": _get_mrp_allowed_start_at(doc, data, sales_order=sales_order),
					"fallback_reason": "",
				}
			)

	for field in ("required_finish_at", "due_at", "required_at"):
		if data.get(field):
			due_at, normalised = _normalise_mrp_due_datetime(data.get(field))
			return frappe._dict(
				{
					"anchor_type": MRP_ANCHOR_BACKWARD_FROM_DUE_DATE,
					"due_at": due_at,
					"planned_start_at": planned_start_at,
					"schedule_anchor_at": due_at,
					"schedule_anchor_source": f"Production Plan Item.{field}",
					"schedule_anchor_confidence": MRP_ANCHOR_CONFIDENCE_EXACT_DUE_DATE,
					"normalised_from_date": normalised,
					"earliest_start_at": _get_mrp_allowed_start_at(doc, data),
					"fallback_reason": "",
				}
			)

	return frappe._dict(
		{
			"anchor_type": MRP_ANCHOR_FORWARD_FROM_PLANNED_START,
			"due_at": None,
			"planned_start_at": planned_start_at,
			"schedule_anchor_at": planned_start_at,
			"schedule_anchor_source": "Fallback Planned Start",
			"schedule_anchor_confidence": MRP_ANCHOR_CONFIDENCE_FALLBACK_START,
			"normalised_from_date": 0,
			"earliest_start_at": planned_start_at,
			"fallback_reason": "No committed due date was available",
		}
	)


def _get_child_mrp_demand_anchor(parent_anchor, required_at, source=None):
	return frappe._dict(
		{
			"anchor_type": parent_anchor.get("anchor_type") if parent_anchor else MRP_ANCHOR_BACKWARD_FROM_DUE_DATE,
			"due_at": get_datetime(required_at),
			"planned_start_at": get_datetime(required_at),
			"schedule_anchor_at": get_datetime(required_at),
			"schedule_anchor_source": source or MRP_ANCHOR_PARENT_REQUIREMENT,
			"schedule_anchor_confidence": MRP_ANCHOR_CONFIDENCE_EXACT_DUE_DATE,
			"normalised_from_date": 0,
			"earliest_start_at": parent_anchor.get("earliest_start_at") if parent_anchor else None,
			"fallback_reason": "",
		}
	)


def _get_mrp_anchor_fields(anchor, due_at=None):
	anchor = anchor or frappe._dict()
	return {
		"due_at": get_datetime(due_at or anchor.get("due_at")) if (due_at or anchor.get("due_at")) else None,
		"schedule_anchor_type": anchor.get("anchor_type"),
		"schedule_anchor_at": anchor.get("schedule_anchor_at"),
		"schedule_anchor_source": anchor.get("schedule_anchor_source"),
		"schedule_anchor_confidence": anchor.get("schedule_anchor_confidence"),
		"earliest_start_at": anchor.get("earliest_start_at"),
		"schedule_anchor_normalised_from_date": cint(anchor.get("normalised_from_date")),
	}


def _get_mrp_schedule_metadata(row):
	row = row or frappe._dict()
	return {field: row.get(field) for field in MRP_SCHEDULE_METADATA_FIELDS}


def _get_mrp_schedule_timing(start_at, anchor, kind="manufacturing"):
	if not start_at or not anchor or not anchor.get("earliest_start_at"):
		return frappe._dict({"status": MRP_TIMING_ON_TIME, "reason": ""})

	start_at = get_datetime(start_at)
	earliest_start_at = get_datetime(anchor.earliest_start_at)
	if start_at >= earliest_start_at:
		return frappe._dict({"status": MRP_TIMING_ON_TIME, "reason": ""})

	if kind == "material":
		return frappe._dict(
			{
				"status": MRP_TIMING_LATE_RELEASE,
				"reason": _("Procurement should start before {0}").format(earliest_start_at),
			}
		)

	return frappe._dict(
		{
			"status": MRP_TIMING_MANUFACTURING_START_IN_PAST,
			"reason": _("Manufacturing should start before {0}").format(earliest_start_at),
		}
	)


def _get_mrp_purchase_lead_time(item_code):
	if not item_code or not frappe.db.exists("Item Lead Time", item_code):
		return frappe._dict({"days": 0, "purchase_time": 0, "buffer_time": 0, "source": "No Lead Time"})

	lead_time = frappe.db.get_value(
		"Item Lead Time", item_code, ["purchase_time", "buffer_time"], as_dict=True
	)
	purchase_time = flt(lead_time.purchase_time)
	buffer_time = flt(lead_time.buffer_time)
	return frappe._dict(
		{
			"days": purchase_time + buffer_time,
			"purchase_time": purchase_time,
			"buffer_time": buffer_time,
			"source": "Item Lead Time",
		}
	)


def _get_mrp_material_release_at(item_code, material_request_type, required_at):
	required_at = get_datetime(required_at)
	if material_request_type != "Purchase":
		return required_at

	lead_time = _get_mrp_purchase_lead_time(item_code)
	if lead_time.days > 0:
		return required_at - relativedelta(days=lead_time.days)

	return required_at


@frappe.whitelist()
def get_mrp_work_order_proposals(doc):
	if isinstance(doc, str):
		doc = frappe._dict(json.loads(doc))
	else:
		doc = frappe._dict(doc)

	company = doc.get("company")
	po_items = doc.get("po_items") if doc.get("po_items") else doc.get("items")
	if not po_items or not [row.get("item_code") for row in po_items if row.get("item_code")]:
		frappe.throw(
			_("Items to Manufacture are required to calculate MRP Work Order proposals."),
			title=_("Items Required"),
		)

	mrp_run_id = _make_mrp_run_id(doc)
	events = []
	schedule_cache = {}
	for data in po_items:
		events.extend(
			generate_work_order_events_for_production_plan_item(
				doc,
				frappe._dict(data),
				company,
				schedule_cache=schedule_cache,
			)
		)

	events = _net_requirement_events(events, company, doc)
	work_order_proposals = []
	operation_proposals = []

	for event in sorted(
		events,
		key=lambda row: (
			get_datetime(row.get("planned_start_at") or row.get("required_at")),
			row.get("bom_level"),
			row.get("item_code"),
		),
	):
		proposal_id = _make_mrp_proposal_id(
			"WO",
			mrp_run_id,
			event.get("production_plan_item"),
			event.get("bom_path"),
			event.get("item_code"),
			event.get("required_at"),
		)
		proposal = _serialise_mrp_work_order_proposal(mrp_run_id, proposal_id, event)
		work_order_proposals.append(proposal)

		for operation in event.get("operations") or []:
			operation_proposals.append(
				_serialise_mrp_operation_proposal(mrp_run_id, proposal_id, event, operation)
			)

	return frappe._dict(
		{
			"mrp_run_id": mrp_run_id,
			"work_order_proposals": work_order_proposals,
			"operation_proposals": operation_proposals,
		}
	)


def generate_work_order_events_for_production_plan_item(
	doc, data, company, schedule_cache=None, parent_required_at=None, parent_anchor=None
):
	schedule_cache = schedule_cache or {}
	planned_qty = flt(data.get("required_qty") or data.get("planned_qty") or 1)
	schedule_anchor = _resolve_mrp_demand_anchor(
		doc, data, parent_required_at=parent_required_at, parent_anchor=parent_anchor
	)
	planned_start_at = schedule_anchor.planned_start_at
	finish_at = schedule_anchor.due_at if schedule_anchor.anchor_type == MRP_ANCHOR_BACKWARD_FROM_DUE_DATE else None
	bom_no = data.get("bom") if data.get("required_qty") else data.get("bom_no")

	if not bom_no:
		return []

	if not planned_qty:
		frappe.throw(_("For row {0}: Enter Planned Qty").format(data.get("idx")))

	return _generate_bom_work_order_events(
		doc=doc,
		bom_no=bom_no,
		planned_qty=planned_qty,
		company=company,
		include_exploded_items=cint(data.get("include_exploded_items")),
		include_subcontracted_items=doc.get("include_subcontracted_items"),
		planned_start_at=planned_start_at,
		finish_at=finish_at,
		required_at_confidence=None,
		sales_order=data.get("sales_order"),
		sales_order_item=data.get("sales_order_item"),
		production_plan_item=data.get("name"),
		main_item_code=data.get("item_code"),
		top_bom_no=bom_no,
		bom_path=bom_no,
		bom_level=0,
		target_warehouse=data.get("warehouse"),
		parent_item_code=None,
		parent_bom_no=None,
		parent_operation=None,
		parent_operation_row_id=None,
		emit_work_order=True,
		schedule_cache=schedule_cache,
		schedule_anchor=schedule_anchor,
	)


def _generate_bom_work_order_events(
	doc,
	bom_no,
	planned_qty,
	company,
	include_exploded_items,
	include_subcontracted_items,
	planned_start_at,
	finish_at,
	required_at_confidence,
	sales_order,
	sales_order_item,
	production_plan_item,
	main_item_code,
	top_bom_no,
	bom_path,
	bom_level,
	target_warehouse,
	parent_item_code,
	parent_bom_no,
	parent_operation,
	parent_operation_row_id,
	emit_work_order,
	schedule_cache,
	schedule_anchor,
):
	if not bom_no:
		return []

	bom = frappe.get_cached_doc("BOM", bom_no)
	item_details = _get_item_mrp_details(bom.item, company)
	schedule = _get_cached_operation_schedule(
		schedule_cache,
		company,
		bom_no,
		planned_qty,
		planned_start_at,
		finish_at=finish_at,
		use_multi_level_bom=0,
	)
	target_warehouse = _get_mrp_work_order_target_warehouse(
		doc, bom, item_details, target_warehouse
	)
	node_confidence = (
		MRP_CONFIDENCE_EXACT_OPERATION if schedule.operations else MRP_CONFIDENCE_ROUGH_CUT
	)
	schedule_confidence = _combine_schedule_confidence(required_at_confidence, node_confidence)
	manufacturing_timing = _get_mrp_schedule_timing(schedule.start_at, schedule_anchor)

	events = []
	if emit_work_order and not cint(item_details.is_sub_contracted_item):
		anchor_fields = _get_mrp_anchor_fields(schedule_anchor, due_at=schedule.end_at)
		events.append(
			frappe._dict(
				{
					"item_code": bom.item,
					"item_name": item_details.item_name,
					"description": bom.get("description") or item_details.description,
					"stock_uom": item_details.stock_uom,
					"warehouse": target_warehouse,
					"source_warehouse": bom.get("default_source_warehouse"),
					"required_qty": flt(planned_qty),
					"required_at": get_datetime(schedule.end_at),
					"release_date": getdate(schedule.start_at),
					"sales_order": sales_order,
					"sales_order_item": sales_order_item,
					"production_plan_item": production_plan_item,
					"main_item_code": main_item_code,
					"parent_item_code": parent_item_code,
					"parent_bom_no": parent_bom_no,
					"parent_operation": parent_operation,
					"parent_operation_row_id": parent_operation_row_id,
					"main_bom": top_bom_no,
					"bom_no": bom_no,
					"bom_path": bom_path,
					"bom_level": cint(bom_level),
					"planned_start_at": get_datetime(schedule.start_at),
					"planned_end_at": get_datetime(schedule.end_at),
					**anchor_fields,
					"schedule_timing_status": manufacturing_timing.status,
					"late_release_reason": manufacturing_timing.reason,
					"schedule_confidence": schedule_confidence,
					"fallback_reason": "" if schedule.operations else "BOM has no operations",
					"operations": copy.deepcopy(schedule.operations),
					"material_request_type": "Manufacture",
					"is_safety_stock": 0,
				}
			)
		)

	if not include_exploded_items:
		return events

	bom_qty = flt(bom.quantity) or 1.0
	bom_items = frappe.get_all(
		"BOM Item",
		filters={"parent": bom_no, "docstatus": ("<", 2)},
		fields=[
			"name",
			"idx",
			"item_code",
			"stock_qty",
			"source_warehouse",
			"operation",
			"operation_row_id",
			"bom_no",
			"do_not_explode",
			"is_phantom_item",
		],
		order_by="idx asc",
	)

	for bom_item in bom_items:
		bom_item = frappe._dict(bom_item)
		child_bom_no = bom_item.get("bom_no")
		if not child_bom_no or cint(bom_item.get("do_not_explode")):
			continue

		child_details = _get_item_mrp_details(bom_item.item_code, company)
		if cint(child_details.is_sub_contracted_item) and not cint(include_subcontracted_items):
			continue

		child_required_qty = flt(planned_qty) * flt(bom_item.stock_qty) / bom_qty
		child_required_at, child_confidence, _fallback_reason = _get_required_at_for_bom_item(
			schedule, bom_item
		)
		child_anchor = _get_child_mrp_demand_anchor(
			schedule_anchor, child_required_at, source=MRP_ANCHOR_PARENT_REQUIREMENT
		)
		child_bom_path = f"{bom_path}/{cint(bom_item.idx)}:{bom_item.item_code}"
		events.extend(
			_generate_bom_work_order_events(
				doc=doc,
				bom_no=child_bom_no,
				planned_qty=child_required_qty,
				company=company,
				include_exploded_items=include_exploded_items,
				include_subcontracted_items=include_subcontracted_items,
				planned_start_at=child_required_at,
				finish_at=child_required_at,
				required_at_confidence=child_confidence,
				sales_order=sales_order,
				sales_order_item=sales_order_item,
				production_plan_item=production_plan_item,
				main_item_code=main_item_code,
				top_bom_no=top_bom_no,
				bom_path=child_bom_path,
				bom_level=bom_level + 1,
				target_warehouse=bom_item.get("source_warehouse"),
				parent_item_code=bom.item,
				parent_bom_no=bom_no,
				parent_operation=bom_item.get("operation"),
				parent_operation_row_id=bom_item.get("operation_row_id"),
				emit_work_order=not cint(bom_item.get("is_phantom_item")),
				schedule_cache=schedule_cache,
				schedule_anchor=child_anchor,
			)
		)

	return events


def _get_mrp_work_order_target_warehouse(doc, bom, item_details, target_warehouse=None):
	item_group_defaults = get_item_group_defaults(bom.item, doc.get("company"))
	return (
		target_warehouse
		or doc.get("sub_assembly_warehouse")
		or doc.get("for_warehouse")
		or item_details.get("default_warehouse")
		or bom.get("fg_warehouse")
		or item_group_defaults.get("default_warehouse")
	)


def _combine_schedule_confidence(*confidences):
	priority = [
		MRP_CONFIDENCE_ROUGH_CUT,
		MRP_CONFIDENCE_ROUTING_ESTIMATED,
		MRP_CONFIDENCE_BOM_NODE_START_CONSERVATIVE,
		MRP_CONFIDENCE_EXACT_OPERATION,
	]
	normalised = [_normalise_schedule_confidence(confidence) for confidence in confidences if confidence]
	for confidence in priority:
		if confidence in normalised:
			return confidence
	return MRP_CONFIDENCE_EXACT_OPERATION


def _normalise_schedule_confidence(confidence):
	return {
		"Fallback": MRP_CONFIDENCE_BOM_NODE_START_CONSERVATIVE,
		"Operation": MRP_CONFIDENCE_EXACT_OPERATION,
		"Operation Row": MRP_CONFIDENCE_EXACT_OPERATION,
	}.get(confidence, confidence)


def _make_mrp_run_id(doc):
	base = f"{doc.get('name') or 'new-production-plan'}-{now_datetime()}"
	return "MRP-RUN-" + hashlib.sha1(base.encode("utf-8")).hexdigest()[:16].upper()


def _make_mrp_proposal_id(*parts):
	key = "|".join(str(part or "") for part in parts)
	return "MRP-" + hashlib.sha1(key.encode("utf-8")).hexdigest()[:16].upper()


def _get_mrp_coverage_status(event):
	if flt(event.get("shortage_qty")) <= 0:
		return "Covered"
	if flt(event.get("late_supply_qty")) >= flt(event.get("shortage_qty")):
		return "Late Supply"
	return "Shortage"


def _serialise_mrp_work_order_proposal(mrp_run_id, proposal_id, event):
	return {
		"proposal_id": proposal_id,
		"mrp_run_id": mrp_run_id,
		"proposal_status": "Open" if flt(event.get("shortage_qty")) > 0 else "Skipped",
		"item_code": event.get("item_code"),
		"item_name": event.get("item_name"),
		"description": event.get("description"),
		"stock_uom": event.get("stock_uom"),
		"bom_no": event.get("bom_no"),
		"planned_qty": flt(event.get("required_qty")),
		"required_qty": flt(event.get("required_qty")),
		"allocated_qty": flt(event.get("allocated_qty")),
		"shortage_qty": flt(event.get("shortage_qty")),
		"late_supply_qty": flt(event.get("late_supply_qty")),
		"warehouse": event.get("warehouse"),
		"source_warehouse": event.get("source_warehouse"),
		"required_at": event.get("required_at"),
			"planned_start_at": event.get("planned_start_at"),
			"planned_end_at": event.get("planned_end_at"),
			**_get_mrp_schedule_metadata(event),
			"schedule_confidence": event.get("schedule_confidence"),
			"fallback_reason": event.get("fallback_reason"),
			"coverage_status": _get_mrp_coverage_status(event),
		"production_plan_item": event.get("production_plan_item"),
		"parent_item_code": event.get("parent_item_code"),
		"parent_bom_no": event.get("parent_bom_no"),
		"parent_operation": event.get("parent_operation"),
		"sales_order": event.get("sales_order"),
		"sales_order_item": event.get("sales_order_item"),
		"bom_path": event.get("bom_path"),
		"bom_level": cint(event.get("bom_level")),
		"requirement_trace": json.dumps(_serialise_mrp_work_order_event(event), default=str),
	}


def _serialise_mrp_operation_proposal(mrp_run_id, work_order_proposal_id, event, operation):
	return {
		"proposal_id": _make_mrp_proposal_id(
			"OP",
			work_order_proposal_id,
			operation.get("idx"),
			operation.get("operation"),
			operation.get("planned_start_time"),
		),
		"mrp_run_id": mrp_run_id,
		"work_order_proposal_id": work_order_proposal_id,
		"item_code": event.get("item_code"),
		"bom_no": event.get("bom_no"),
		"operation": operation.get("operation"),
		"operation_row_id": cint(operation.get("idx")),
		"sequence_id": cint(operation.get("sequence_id")),
		"workstation_type": operation.get("workstation_type"),
		"workstation": operation.get("workstation"),
		"supplier": operation.get("supplier"),
		"is_subcontracted": cint(operation.get("is_subcontracted")),
		"planned_start_at": operation.get("planned_start_time"),
		"planned_end_at": operation.get("planned_end_time"),
			"duration_minutes": flt(operation.get("time_in_mins")),
			"schedule_status": "Calculated Plan",
			**_get_mrp_schedule_metadata(event),
			"schedule_confidence": event.get("schedule_confidence"),
		}


def _serialise_mrp_work_order_event(event):
	return {
		"item_code": event.get("item_code"),
		"bom_no": event.get("bom_no"),
		"bom_path": event.get("bom_path"),
		"bom_level": cint(event.get("bom_level")),
		"required_qty": flt(event.get("required_qty")),
		"allocated_qty": flt(event.get("allocated_qty")),
		"shortage_qty": flt(event.get("shortage_qty")),
		"late_supply_qty": flt(event.get("late_supply_qty")),
		"warehouse": event.get("warehouse"),
		"source_warehouse": event.get("source_warehouse"),
		"required_at": event.get("required_at"),
			"planned_start_at": event.get("planned_start_at"),
			"planned_end_at": event.get("planned_end_at"),
			**_get_mrp_schedule_metadata(event),
			"schedule_confidence": event.get("schedule_confidence"),
			"fallback_reason": event.get("fallback_reason"),
		"parent_item_code": event.get("parent_item_code"),
		"parent_bom_no": event.get("parent_bom_no"),
		"parent_operation": event.get("parent_operation"),
	}


def generate_requirement_events_for_production_plan_item(
	doc, data, company, schedule_cache=None, parent_required_at=None, parent_anchor=None
):
	schedule_cache = schedule_cache or {}
	planned_qty = flt(data.get("required_qty") or data.get("planned_qty") or 1)
	sales_order = data.get("sales_order")
	schedule_anchor = _resolve_mrp_demand_anchor(
		doc, data, parent_required_at=parent_required_at, parent_anchor=parent_anchor
	)
	planned_start_at = schedule_anchor.planned_start_at
	finish_at = schedule_anchor.due_at if schedule_anchor.anchor_type == MRP_ANCHOR_BACKWARD_FROM_DUE_DATE else None

	if data.get("bom") or data.get("bom_no"):
		bom_no = data.get("bom") if data.get("required_qty") else data.get("bom_no")
		if not planned_qty:
			frappe.throw(_("For row {0}: Enter Planned Qty").format(data.get("idx")))

		return _generate_bom_requirement_events(
			doc=doc,
			bom_no=bom_no,
			planned_qty=planned_qty,
			company=company,
			include_non_stock_items=1 if data.get("required_qty") else doc.get("include_non_stock_items"),
			include_subcontracted_items=1
			if data.get("required_qty")
			else doc.get("include_subcontracted_items"),
			include_exploded_items=cint(data.get("include_exploded_items")),
			planned_start_at=planned_start_at,
			finish_at=finish_at,
			sales_order=sales_order,
			sales_order_item=data.get("sales_order_item"),
			main_item_code=data.get("item_code"),
			top_bom_no=bom_no,
			bom_path=bom_no,
			bom_level=0,
			schedule_cache=schedule_cache,
			schedule_anchor=schedule_anchor,
		)

	if data.get("item_code"):
		return [
			_get_direct_requirement_event(
				doc,
				data.get("item_code"),
				planned_qty,
				company,
				required_at=finish_at or planned_start_at,
				sales_order=sales_order,
				sales_order_item=data.get("sales_order_item"),
				main_item_code=data.get("item_code"),
				schedule_anchor=schedule_anchor,
			)
		]

	return []


def _generate_bom_requirement_events(
	doc,
	bom_no,
	planned_qty,
	company,
	include_non_stock_items,
	include_subcontracted_items,
	include_exploded_items,
	planned_start_at,
	finish_at,
	sales_order,
	sales_order_item,
	main_item_code,
	top_bom_no,
	bom_path,
	bom_level,
	schedule_cache,
	schedule_anchor,
):
	if not bom_no:
		return []

	bom = frappe.get_cached_doc("BOM", bom_no)
	bom_qty = flt(bom.quantity) or 1.0
	schedule = _get_cached_operation_schedule(
		schedule_cache,
		company,
		bom_no,
		planned_qty,
		planned_start_at,
		finish_at=finish_at,
		use_multi_level_bom=include_exploded_items,
	)

	events = []
	bom_items = frappe.get_all(
		"BOM Item",
		filters={"parent": bom_no, "docstatus": ("<", 2)},
		fields=[
			"name",
			"idx",
			"item_code",
			"item_name",
			"description",
			"stock_qty",
			"stock_uom",
			"source_warehouse",
			"operation",
			"operation_row_id",
			"bom_no",
			"do_not_explode",
			"is_phantom_item",
			"is_sub_assembly_item",
		],
		order_by="idx asc",
	)

	for bom_item in bom_items:
		bom_item = frappe._dict(bom_item)
		item_details = _get_item_mrp_details(bom_item.item_code, company)
		if not include_non_stock_items and not cint(item_details.is_stock_item) and not bom_item.is_phantom_item:
			continue

		required_qty = flt(planned_qty) * flt(bom_item.stock_qty) / bom_qty
		required_at, schedule_confidence, fallback_reason = _get_required_at_for_bom_item(
			schedule, bom_item
		)
		child_bom_path = f"{bom_path}/{cint(bom_item.idx)}:{bom_item.item_code}"
		can_explode = bom_item.get("bom_no") and not cint(bom_item.get("do_not_explode"))
		should_explode = can_explode and (
			cint(bom_item.get("is_phantom_item")) or cint(include_exploded_items)
		)

		if should_explode and (
			cint(bom_item.get("is_phantom_item"))
			or not cint(item_details.is_sub_contracted_item)
			or cint(include_subcontracted_items)
		):
			child_anchor = _get_child_mrp_demand_anchor(
				schedule_anchor, required_at, source=MRP_ANCHOR_PARENT_REQUIREMENT
			)
			events.extend(
				_generate_bom_requirement_events(
					doc=doc,
					bom_no=bom_item.bom_no,
					planned_qty=required_qty,
					company=company,
					include_non_stock_items=include_non_stock_items,
					include_subcontracted_items=include_subcontracted_items,
					include_exploded_items=include_exploded_items,
					planned_start_at=required_at,
					finish_at=required_at,
					sales_order=sales_order,
					sales_order_item=sales_order_item,
					main_item_code=main_item_code,
					top_bom_no=top_bom_no,
					bom_path=child_bom_path,
					bom_level=bom_level + 1,
					schedule_cache=schedule_cache,
					schedule_anchor=child_anchor,
				)
			)
			continue

		material_anchor = _get_child_mrp_demand_anchor(
			schedule_anchor, required_at, source=MRP_ANCHOR_CONSUMING_OPERATION
		)
		event = _make_requirement_event(
			doc=doc,
			bom_item=bom_item,
			item_details=item_details,
			company=company,
			required_qty=required_qty,
			required_at=required_at,
			sales_order=sales_order,
			sales_order_item=sales_order_item,
			main_item_code=main_item_code,
			parent_item_code=bom.item,
			top_bom_no=top_bom_no,
			bom_no=bom_no,
			bom_path=child_bom_path,
			bom_level=bom_level,
			schedule_confidence=schedule_confidence,
			fallback_reason=fallback_reason,
			schedule_anchor=material_anchor,
		)
		events.append(event)

	return events


def _get_cached_operation_schedule(
	schedule_cache,
	company,
	bom_no,
	planned_qty,
	planned_start_at,
	finish_at=None,
	use_multi_level_bom=None,
):
	key = (
		bom_no,
		flt(planned_qty),
		str(get_datetime(planned_start_at or now_datetime())),
		str(get_datetime(finish_at)) if finish_at else "",
		cint(use_multi_level_bom),
	)
	if key not in schedule_cache:
		schedule_cache[key] = build_operation_schedule_for_planning(
			company,
			bom_no,
			planned_qty,
			planned_start_at=planned_start_at,
			use_multi_level_bom=use_multi_level_bom,
			finish_at=finish_at,
		)

	return schedule_cache[key]


def _get_required_at_for_bom_item(schedule, bom_item):
	if bom_item.get("operation_row_id") and schedule.by_row_id.get(cint(bom_item.operation_row_id)):
		return (
			schedule.by_row_id[cint(bom_item.operation_row_id)].planned_start_time,
			MRP_CONFIDENCE_EXACT_OPERATION,
			"",
		)

	if bom_item.get("operation") and schedule.by_operation.get(bom_item.operation):
		return (
			schedule.by_operation[bom_item.operation].planned_start_time,
			MRP_CONFIDENCE_EXACT_OPERATION,
			"",
		)

	if schedule.operations:
		return (
			schedule.operations[0].planned_start_time,
			MRP_CONFIDENCE_BOM_NODE_START_CONSERVATIVE,
			"No matching BOM operation",
		)

	return schedule.start_at, MRP_CONFIDENCE_ROUGH_CUT, "BOM has no operations"


def _get_item_mrp_details(item_code, company):
	item_details = frappe.get_cached_value(
		"Item",
		item_code,
		[
			"name",
			"item_name",
			"description",
			"stock_uom",
			"purchase_uom",
			"min_order_qty",
			"safety_stock",
			"default_material_request_type",
			"is_stock_item",
			"is_sub_contracted_item",
		],
		as_dict=1,
	)
	item_details.default_warehouse = frappe.db.get_value(
		"Item Default", {"parent": item_code, "company": company}, "default_warehouse"
	)
	item_details.purchase_uom = item_details.purchase_uom or item_details.stock_uom
	item_details.conversion_factor = (
		get_uom_conversion_factor(item_code, item_details.purchase_uom) or 1.0
		if item_details.purchase_uom != item_details.stock_uom
		else 1.0
	)

	return item_details


def _get_direct_requirement_event(
	doc,
	item_code,
	required_qty,
	company,
	required_at,
	sales_order=None,
	sales_order_item=None,
	main_item_code=None,
	schedule_anchor=None,
):
	item_details = _get_item_mrp_details(item_code, company)
	bom_item = frappe._dict(
		{
			"item_code": item_code,
			"item_name": item_details.item_name,
			"description": item_details.description,
			"stock_uom": item_details.stock_uom,
			"source_warehouse": None,
			"operation": None,
			"operation_row_id": None,
		}
	)

	return _make_requirement_event(
		doc=doc,
		bom_item=bom_item,
		item_details=item_details,
		company=company,
		required_qty=required_qty,
		required_at=required_at,
		sales_order=sales_order,
		sales_order_item=sales_order_item,
		main_item_code=main_item_code or item_code,
		parent_item_code=main_item_code or item_code,
		top_bom_no=None,
		bom_no=None,
		bom_path=item_code,
		bom_level=0,
		schedule_confidence=MRP_CONFIDENCE_ROUGH_CUT,
		fallback_reason="Direct item requirement",
		schedule_anchor=schedule_anchor,
	)


def _make_requirement_event(
	doc,
	bom_item,
	item_details,
	company,
	required_qty,
	required_at,
	sales_order,
	sales_order_item,
	main_item_code,
	parent_item_code,
	top_bom_no,
	bom_no,
	bom_path,
	bom_level,
	schedule_confidence,
	fallback_reason,
	schedule_anchor,
):
	item_group_defaults = get_item_group_defaults(bom_item.item_code, company)
	warehouse = (
		doc.get("for_warehouse")
		or bom_item.get("source_warehouse")
		or item_details.get("default_warehouse")
		or item_group_defaults.get("default_warehouse")
	)
	release_at = _get_mrp_material_release_at(
		bom_item.item_code, item_details.default_material_request_type, required_at
	)
	timing = _get_mrp_schedule_timing(release_at, schedule_anchor, kind="material")
	anchor_fields = _get_mrp_anchor_fields(schedule_anchor, due_at=required_at)

	return frappe._dict(
		{
			"item_code": bom_item.item_code,
			"item_name": item_details.item_name or bom_item.get("item_name"),
			"description": bom_item.get("description") or item_details.description,
			"stock_uom": bom_item.get("stock_uom") or item_details.stock_uom,
			"purchase_uom": item_details.purchase_uom or item_details.stock_uom,
			"conversion_factor": item_details.conversion_factor or 1.0,
			"min_order_qty": item_details.min_order_qty,
			"safety_stock": item_details.safety_stock,
			"default_material_request_type": item_details.default_material_request_type,
			"default_warehouse": item_details.default_warehouse,
			"source_warehouse": bom_item.get("source_warehouse"),
				"warehouse": warehouse,
				"required_qty": flt(required_qty),
				"required_at": get_datetime(required_at),
				"release_at": get_datetime(release_at),
				"release_date": getdate(release_at),
				"sales_order": sales_order,
			"sales_order_item": sales_order_item,
			"main_item_code": main_item_code,
			"parent_item_code": parent_item_code,
			"main_bom": top_bom_no,
			"bom_no": bom_no,
			"bom_path": bom_path,
			"bom_level": cint(bom_level),
			"operation": bom_item.get("operation"),
			"operation_row_id": bom_item.get("operation_row_id"),
			**anchor_fields,
			"schedule_timing_status": timing.status,
			"late_release_reason": timing.reason,
			"schedule_confidence": schedule_confidence,
			"fallback_reason": fallback_reason,
			"material_request_type": item_details.default_material_request_type,
			"is_safety_stock": 0,
		}
	)


def _add_safety_stock_requirement_events(events):
	safety_events = []
	seen = set()

	for event in sorted(events, key=lambda row: get_datetime(row.required_at)):
		key = (event.item_code, event.get("warehouse"))
		if key in seen or not flt(event.get("safety_stock")):
			continue

		seen.add(key)
		safety_event = copy.deepcopy(event)
		safety_event.required_qty = flt(event.safety_stock)
		safety_event.is_safety_stock = 1
		safety_event.bom_path = f"{event.bom_path}/safety-stock"
		safety_event.fallback_reason = "Safety stock requirement"
		safety_events.append(safety_event)

	return events + safety_events


def _net_requirement_events(events, company, doc=None):
	if not events:
		return []

	timelines = _get_supply_timelines(events, company, doc)

	for event in sorted(events, key=lambda row: (get_datetime(row.required_at), row.item_code)):
		key = (event.item_code, event.get("warehouse"))
		timeline = timelines[key]
		_add_available_supply_until(timeline, event.required_at)

		available_qty = flt(timeline.get("available_qty"))
		event.allocated_qty = min(available_qty, flt(event.required_qty)) if available_qty > 0 else 0
		event.shortage_qty = max(0, flt(event.required_qty) - event.allocated_qty)
		timeline.available_qty = available_qty - event.allocated_qty
		event.late_supply_qty, event.late_supply_summary = _get_late_supply_summary(
			timeline, event.required_at, event.shortage_qty
		)

	return events


def _get_supply_timelines(events, company, doc=None):
	timelines = defaultdict(
		lambda: frappe._dict(
			{
				"available_qty": 0.0,
				"future_supplies": [],
				"future_demands": [],
				"supply_cursor": 0,
				"demand_cursor": 0,
			}
		)
	)
	items = sorted({event.item_code for event in events if event.get("item_code")})
	if not items:
		return timelines

	_add_bin_stock_to_timelines(timelines, items, company)
	_add_purchase_order_supply_to_timelines(timelines, items, company)
	_add_subcontracting_order_supply_to_timelines(timelines, items, company)
	_add_work_order_supply_to_timelines(timelines, items, company)
	_add_sales_order_demand_to_timelines(timelines, items, company)
	_add_work_order_raw_material_demand_to_timelines(timelines, items, company)
	_add_production_plan_demand_to_timelines(timelines, items, company, doc)

	for timeline in timelines.values():
		timeline.future_supplies = sorted(
			timeline.future_supplies, key=lambda row: get_datetime(row.available_at)
		)
		timeline.future_demands = sorted(
			timeline.future_demands, key=lambda row: get_datetime(row.required_at)
		)

	return timelines


def _add_supply_to_timeline(timelines, item_code, warehouse, qty, available_at, source_type, source_name):
	if flt(qty) <= 0:
		return

	supply = frappe._dict(
		{
			"qty": flt(qty),
			"available_at": get_datetime(available_at or now_datetime()),
			"source_type": source_type,
			"source_name": source_name,
		}
	)
	keys = {(item_code, None)}
	if warehouse:
		keys.add((item_code, warehouse))

	for key in keys:
		timelines[key].future_supplies.append(copy.deepcopy(supply))


def _add_demand_to_timeline(timelines, item_code, warehouse, qty, required_at, source_type, source_name):
	if flt(qty) <= 0:
		return

	demand = frappe._dict(
		{
			"qty": flt(qty),
			"required_at": get_datetime(required_at or now_datetime()),
			"source_type": source_type,
			"source_name": source_name,
		}
	)
	keys = {(item_code, None)}
	if warehouse:
		keys.add((item_code, warehouse))

	for key in keys:
		timelines[key].future_demands.append(copy.deepcopy(demand))


def _add_bin_stock_to_timelines(timelines, items, company):
	bin_table = frappe.qb.DocType("Bin")
	warehouse_table = frappe.qb.DocType("Warehouse")
	query = (
		frappe.qb.from_(bin_table)
		.join(warehouse_table)
		.on(warehouse_table.name == bin_table.warehouse)
		.select(
			bin_table.item_code,
			bin_table.warehouse,
			bin_table.actual_qty,
		)
		.where((bin_table.item_code.isin(items)) & (warehouse_table.company == company))
	)

	for row in query.run(as_dict=True):
		available_qty = flt(row.actual_qty)
		timelines[(row.item_code, row.warehouse)].available_qty += available_qty
		timelines[(row.item_code, None)].available_qty += available_qty


def _add_purchase_order_supply_to_timelines(timelines, items, company):
	purchase_order = frappe.qb.DocType("Purchase Order")
	purchase_order_item = frappe.qb.DocType("Purchase Order Item")
	query = (
		frappe.qb.from_(purchase_order)
		.join(purchase_order_item)
		.on(purchase_order.name == purchase_order_item.parent)
		.select(
			purchase_order.name.as_("source_name"),
			purchase_order_item.item_code,
			purchase_order_item.warehouse,
			(
				(purchase_order_item.qty - purchase_order_item.received_qty)
				* purchase_order_item.conversion_factor
			).as_("qty"),
			purchase_order_item.expected_delivery_date,
			purchase_order_item.schedule_date,
		)
		.where(
			(purchase_order.docstatus == 1)
			& (purchase_order.company == company)
			& (purchase_order.status.notin(["Closed", "Delivered", "Completed", "Received"]))
			& (purchase_order_item.item_code.isin(items))
			& (purchase_order_item.qty > purchase_order_item.received_qty)
			& (IfNull(purchase_order_item.delivered_by_supplier, 0) == 0)
		)
	)

	for row in query.run(as_dict=True):
		available_at = row.expected_delivery_date or row.schedule_date or nowdate()
		_add_supply_to_timeline(
			timelines,
			row.item_code,
			row.warehouse,
			row.qty,
			available_at,
			"Purchase Order",
			row.source_name,
		)


def _add_subcontracting_order_supply_to_timelines(timelines, items, company):
	if not frappe.db.exists("DocType", "Subcontracting Order"):
		return

	subcontracting_order = frappe.qb.DocType("Subcontracting Order")
	subcontracting_order_item = frappe.qb.DocType("Subcontracting Order Item")
	query = (
		frappe.qb.from_(subcontracting_order)
		.join(subcontracting_order_item)
		.on(subcontracting_order.name == subcontracting_order_item.parent)
		.select(
			subcontracting_order.name.as_("source_name"),
			subcontracting_order_item.item_code,
			subcontracting_order_item.warehouse,
			(
				(subcontracting_order_item.qty - subcontracting_order_item.received_qty)
				* subcontracting_order_item.conversion_factor
			).as_("qty"),
			subcontracting_order_item.expected_delivery_date,
			subcontracting_order_item.schedule_date,
		)
		.where(
			(subcontracting_order.docstatus == 1)
			& (subcontracting_order.company == company)
			& (subcontracting_order.status.notin(["Stopped", "Closed", "Completed"]))
			& (subcontracting_order_item.item_code.isin(items))
			& (subcontracting_order_item.qty > subcontracting_order_item.received_qty)
		)
	)

	for row in query.run(as_dict=True):
		available_at = row.expected_delivery_date or row.schedule_date or nowdate()
		_add_supply_to_timeline(
			timelines,
			row.item_code,
			row.warehouse,
			row.qty,
			available_at,
			"Subcontracting Order",
			row.source_name,
		)


def _add_work_order_supply_to_timelines(timelines, items, company):
	work_order = frappe.qb.DocType("Work Order")
	query = (
		frappe.qb.from_(work_order)
		.select(
			work_order.name.as_("source_name"),
			work_order.production_item.as_("item_code"),
			work_order.fg_warehouse.as_("warehouse"),
			(work_order.qty - work_order.produced_qty).as_("qty"),
			work_order.planned_end_date,
			work_order.expected_delivery_date,
		)
		.where(
			(work_order.docstatus == 1)
			& (work_order.company == company)
			& (work_order.status.notin(["Stopped", "Completed", "Closed"]))
			& (work_order.production_item.isin(items))
			& (work_order.qty > work_order.produced_qty)
		)
	)

	for row in query.run(as_dict=True):
		available_at = row.planned_end_date or row.expected_delivery_date or now_datetime()
		_add_supply_to_timeline(
			timelines,
			row.item_code,
			row.warehouse,
			row.qty,
			available_at,
			"Work Order",
			row.source_name,
		)


def _add_sales_order_demand_to_timelines(timelines, items, company):
	sales_order = frappe.qb.DocType("Sales Order")
	sales_order_item = frappe.qb.DocType("Sales Order Item")
	remaining_stock_qty = sales_order_item.stock_qty - (
		sales_order_item.delivered_qty * sales_order_item.conversion_factor
	)
	query = (
		frappe.qb.from_(sales_order)
		.join(sales_order_item)
		.on(sales_order.name == sales_order_item.parent)
		.select(
			sales_order.name.as_("source_name"),
			sales_order_item.item_code,
			sales_order_item.warehouse,
			remaining_stock_qty.as_("qty"),
			sales_order_item.delivery_date,
		)
		.where(
			(sales_order.docstatus == 1)
			& (sales_order.company == company)
			& (sales_order.status.notin(["Closed", "Completed"]))
			& (sales_order_item.item_code.isin(items))
			& (remaining_stock_qty > 0)
		)
	)

	for row in query.run(as_dict=True):
		_add_demand_to_timeline(
			timelines,
			row.item_code,
			row.warehouse,
			row.qty,
			row.delivery_date or nowdate(),
			"Sales Order",
			row.source_name,
		)


def _add_work_order_raw_material_demand_to_timelines(timelines, items, company):
	work_order = frappe.qb.DocType("Work Order")
	work_order_item = frappe.qb.DocType("Work Order Item")
	remaining_qty = work_order_item.required_qty - work_order_item.transferred_qty
	query = (
		frappe.qb.from_(work_order)
		.join(work_order_item)
		.on(work_order.name == work_order_item.parent)
		.select(
			work_order.name.as_("source_name"),
			work_order_item.item_code,
			work_order_item.source_warehouse.as_("warehouse"),
			remaining_qty.as_("qty"),
			work_order.planned_start_date,
		)
		.where(
			(work_order.docstatus == 1)
			& (work_order.company == company)
			& (work_order.status.notin(["Stopped", "Completed", "Closed"]))
			& (work_order_item.item_code.isin(items))
			& (remaining_qty > 0)
		)
	)

	for row in query.run(as_dict=True):
		_add_demand_to_timeline(
			timelines,
			row.item_code,
			row.warehouse,
			row.qty,
			row.planned_start_date or now_datetime(),
			"Work Order Raw Material",
			row.source_name,
		)


def _add_production_plan_demand_to_timelines(timelines, items, company, doc=None):
	production_plan = frappe.qb.DocType("Production Plan")
	mr_item = frappe.qb.DocType("Material Request Plan Item")
	requirement_qty = (
		Case().when(mr_item.quantity == 0, mr_item.required_bom_qty).else_(mr_item.quantity)
		* mr_item.conversion_factor
	)
	query = (
		frappe.qb.from_(production_plan)
		.join(mr_item)
		.on(production_plan.name == mr_item.parent)
		.select(
			production_plan.name.as_("source_name"),
			mr_item.item_code,
			mr_item.warehouse,
			requirement_qty.as_("qty"),
			mr_item.required_at,
			mr_item.schedule_date,
			production_plan.posting_date,
		)
		.where(
			(production_plan.docstatus == 1)
			& (production_plan.company == company)
			& (production_plan.status.notin(["Completed", "Closed"]))
			& (mr_item.item_code.isin(items))
			& (requirement_qty > 0)
		)
	)

	if doc and doc.get("name"):
		query = query.where(production_plan.name != doc.get("name"))

	for row in query.run(as_dict=True):
		_add_demand_to_timeline(
			timelines,
			row.item_code,
			row.warehouse,
			row.qty,
			row.required_at or row.schedule_date or row.posting_date or nowdate(),
			"Production Plan",
			row.source_name,
		)


def _add_available_supply_until(timeline, required_at):
	required_at = get_datetime(required_at)
	while timeline.supply_cursor < len(timeline.future_supplies):
		supply = timeline.future_supplies[timeline.supply_cursor]
		if get_datetime(supply.available_at) > required_at:
			break

		timeline.available_qty += flt(supply.qty)
		timeline.supply_cursor += 1

	while timeline.demand_cursor < len(timeline.future_demands):
		demand = timeline.future_demands[timeline.demand_cursor]
		if get_datetime(demand.required_at) > required_at:
			break

		timeline.available_qty -= flt(demand.qty)
		timeline.demand_cursor += 1


def _get_late_supply_summary(timeline, required_at, shortage_qty):
	if flt(shortage_qty) <= 0:
		return 0.0, ""

	remaining_shortage = flt(shortage_qty)
	late_supply_qty = 0.0
	late_supply_summary = []
	for supply in timeline.future_supplies[timeline.supply_cursor :]:
		if remaining_shortage <= 0:
			break

		allocated_late_qty = min(remaining_shortage, flt(supply.qty))
		late_supply_qty += allocated_late_qty
		remaining_shortage -= allocated_late_qty
		late_supply_summary.append(
			{
				"source_type": supply.source_type,
				"source_name": supply.source_name,
				"available_at": str(supply.available_at),
				"qty": allocated_late_qty,
			}
		)

	return late_supply_qty, json.dumps(late_supply_summary, default=str)


def _group_requirement_events_into_mr_items(doc, events, company):
	grouped_events = {}
	qty_precision = frappe.get_precision("Material Request Plan Item", "quantity")

	for event in sorted(events, key=lambda row: (get_datetime(row.required_at), row.item_code)):
		required_at = get_datetime(event.required_at)
		key = (
			event.sales_order,
			event.item_code,
			event.get("warehouse"),
			event.get("material_request_type"),
			required_at,
		)
		group = grouped_events.setdefault(
			key,
			frappe._dict(
				{
					"events": [],
					"required_bom_qty": 0.0,
					"shortage_qty": 0.0,
					"allocated_qty": 0.0,
					"late_supply_qty": 0.0,
					"required_at": get_datetime(event.required_at),
					"release_at": get_datetime(
						event.get("release_at") or event.get("release_date") or event.required_at
					),
					"event": event,
				}
			),
		)
		group.events.append(event)
		if not cint(event.get("is_safety_stock")):
			group.required_bom_qty += flt(event.required_qty)
		group.shortage_qty += flt(event.shortage_qty)
		group.allocated_qty += flt(event.allocated_qty)
		group.late_supply_qty += flt(event.late_supply_qty)
		if get_datetime(event.required_at) < get_datetime(group.required_at):
			group.required_at = get_datetime(event.required_at)
		event_release_at = get_datetime(
			event.get("release_at") or event.get("release_date") or event.required_at
		)
		if event_release_at < get_datetime(group.release_at):
			group.release_at = event_release_at

	mr_items = []
	for group in grouped_events.values():
		event = group.event
		required_qty = flt(group.shortage_qty, qty_precision)

		if (
			doc.get("consider_minimum_order_qty")
			and required_qty > 0
			and required_qty < flt(event.min_order_qty)
		):
			required_qty = flt(event.min_order_qty)

		item_details = frappe.get_cached_value("Item", event.item_code, ["purchase_uom", "stock_uom"], as_dict=1)
		material_request_type = event.get("material_request_type")
		request_uom = event.purchase_uom or event.stock_uom
		conversion_factor = 1.0
		if (
			material_request_type == "Purchase"
			and item_details.purchase_uom
			and item_details.purchase_uom != item_details.stock_uom
		):
			request_uom = item_details.purchase_uom
			conversion_factor = (
				get_conversion_factor(event.item_code, item_details.purchase_uom).get("conversion_factor")
				or 1.0
			)

		request_qty = required_qty / conversion_factor
		if request_uom and frappe.db.get_value("UOM", request_uom, "must_be_whole_number"):
			request_qty = ceil(request_qty)

		bin_dict = _get_requirement_bin_summary(event, company)
		mr_items.append(
			{
				"item_code": event.item_code,
				"item_name": event.item_name,
				"quantity": request_qty,
				"conversion_factor": conversion_factor,
				"required_bom_qty": flt(group.required_bom_qty, qty_precision),
				"stock_uom": event.stock_uom,
				"warehouse": event.get("warehouse"),
				"safety_stock": event.safety_stock,
				"actual_qty": bin_dict.get("actual_qty", 0),
				"projected_qty": bin_dict.get("projected_qty", 0),
				"ordered_qty": bin_dict.get("ordered_qty", 0),
				"reserved_qty_for_production": bin_dict.get("reserved_qty_for_production", 0),
				"min_order_qty": event.min_order_qty,
				"material_request_type": material_request_type,
				"sales_order": event.sales_order,
				"description": event.description,
				"uom": request_uom,
				"main_item_code": event.main_item_code,
				"from_bom": event.main_bom,
					"schedule_date": getdate(group.required_at),
					"required_at": group.required_at,
					"release_at": group.release_at,
					"release_date": getdate(group.release_at),
					"schedule_confidence": _get_group_schedule_confidence(group.events),
					**_get_mrp_schedule_metadata(event),
					"due_at": group.required_at,
					"schedule_timing_status": _get_group_schedule_timing_status(group.events),
					"late_release_reason": _get_group_late_release_reason(group.events),
					"allocated_qty": flt(group.allocated_qty, qty_precision),
					"late_supply_qty": flt(group.late_supply_qty, qty_precision),
				"requirement_event_trace": json.dumps(
					[_serialise_requirement_event(row) for row in group.events], default=str
				),
			}
		)

	return mr_items


def _get_requirement_bin_summary(event, company):
	bin_rows = get_bin_details(event, company, for_warehouse=event.get("warehouse"))
	summary = frappe._dict(
		{
			"actual_qty": 0.0,
			"projected_qty": 0.0,
			"ordered_qty": 0.0,
			"reserved_qty_for_production": 0.0,
			"planned_qty": 0.0,
		}
	)
	for row in bin_rows:
		for field in summary:
			summary[field] += flt(row.get(field))

	return summary


def _get_group_schedule_confidence(events):
	confidences = {event.get("schedule_confidence") for event in events}
	legacy_confidences = {
		"Fallback": MRP_CONFIDENCE_BOM_NODE_START_CONSERVATIVE,
		"Operation": MRP_CONFIDENCE_EXACT_OPERATION,
		"Operation Row": MRP_CONFIDENCE_EXACT_OPERATION,
	}
	confidences = {legacy_confidences.get(confidence, confidence) for confidence in confidences}

	for confidence in [
		MRP_CONFIDENCE_ROUGH_CUT,
		MRP_CONFIDENCE_ROUTING_ESTIMATED,
		MRP_CONFIDENCE_BOM_NODE_START_CONSERVATIVE,
		MRP_CONFIDENCE_EXACT_OPERATION,
	]:
		if confidence in confidences:
			return confidence
	return ""


def _get_group_schedule_timing_status(events):
	statuses = {event.get("schedule_timing_status") for event in events}
	for status in [
		MRP_TIMING_INFEASIBLE_WINDOW,
		MRP_TIMING_LATE_RELEASE,
		MRP_TIMING_MANUFACTURING_START_IN_PAST,
		MRP_TIMING_ON_TIME,
	]:
		if status in statuses:
			return status
	return ""


def _get_group_late_release_reason(events):
	reasons = []
	seen = set()
	for event in events:
		reason = event.get("late_release_reason")
		if reason and reason not in seen:
			reasons.append(reason)
			seen.add(reason)

	return "; ".join(reasons)


def _serialise_requirement_event(event):
	return {
		"item_code": event.item_code,
		"warehouse": event.get("warehouse"),
		"source_warehouse": event.get("source_warehouse"),
		"required_qty": flt(event.required_qty),
		"required_at": str(event.required_at),
		"release_at": str(event.get("release_at") or ""),
		"release_date": str(event.release_date),
		"allocated_qty": flt(event.get("allocated_qty")),
		"shortage_qty": flt(event.get("shortage_qty")),
		"late_supply_qty": flt(event.get("late_supply_qty")),
		"late_supply_summary": event.get("late_supply_summary"),
		"parent_item_code": event.get("parent_item_code"),
		"main_item_code": event.get("main_item_code"),
		"bom_no": event.get("bom_no"),
		"bom_path": event.get("bom_path"),
		"bom_level": cint(event.get("bom_level")),
		"operation": event.get("operation"),
		"operation_row_id": event.get("operation_row_id"),
		"material_request_type": event.get("material_request_type"),
		"sales_order": event.get("sales_order"),
		"sales_order_item": event.get("sales_order_item"),
		**_get_mrp_schedule_metadata(event),
		"schedule_confidence": event.get("schedule_confidence"),
		"fallback_reason": event.get("fallback_reason"),
	}


def get_material_request_items(
	doc,
	row,
	sales_order,
	company,
	ignore_existing_ordered_qty,
	include_safety_stock,
	warehouse,
	bin_dict,
	consumed_qty,
):
	required_qty = 0
	item_code = row.get("item_code")

	if not ignore_existing_ordered_qty or bin_dict.get("projected_qty", 0) < 0:
		required_qty = flt(row.get("qty"))
	else:
		key = (item_code, warehouse)
		available_qty = flt(bin_dict.get("projected_qty", 0)) - consumed_qty[key]
		if available_qty > 0:
			required_qty = max(0, flt(row.get("qty")) - available_qty)
			consumed_qty[key] += min(flt(row.get("qty")), available_qty)
		else:
			required_qty = flt(row.get("qty"))

	if doc.get("consider_minimum_order_qty") and required_qty > 0 and required_qty < row["min_order_qty"]:
		required_qty = row["min_order_qty"]

	item_group_defaults = get_item_group_defaults(row.item_code, company)

	if not row["purchase_uom"]:
		row["purchase_uom"] = row["stock_uom"]

	if row["purchase_uom"] != row["stock_uom"]:
		if not (row["conversion_factor"] or frappe.flags.show_qty_in_stock_uom):
			frappe.throw(
				_("UOM Conversion factor ({0} -> {1}) not found for item: {2}").format(
					row["purchase_uom"], row["stock_uom"], row.item_code
				)
			)

			required_qty = required_qty / row["conversion_factor"]

	if frappe.db.get_value("UOM", row["purchase_uom"], "must_be_whole_number"):
		required_qty = ceil(required_qty)

	if include_safety_stock:
		required_qty += flt(row["safety_stock"])

	item_details = frappe.get_cached_value("Item", row.item_code, ["purchase_uom", "stock_uom"], as_dict=1)

	conversion_factor = 1.0
	if (
		row.get("default_material_request_type") == "Purchase"
		and item_details.purchase_uom
		and item_details.purchase_uom != item_details.stock_uom
	):
		conversion_factor = (
			get_conversion_factor(row.item_code, item_details.purchase_uom).get("conversion_factor") or 1.0
		)

	return {
		"item_code": row.item_code,
		"item_name": row.item_name,
		"quantity": required_qty / conversion_factor,
		"conversion_factor": conversion_factor,
		"required_bom_qty": row.get("qty"),
		"stock_uom": row.get("stock_uom"),
		"warehouse": warehouse
		or row.get("source_warehouse")
		or row.get("default_warehouse")
		or item_group_defaults.get("default_warehouse"),
		"safety_stock": row.safety_stock,
		"actual_qty": bin_dict.get("actual_qty", 0),
		"projected_qty": bin_dict.get("projected_qty", 0),
		"ordered_qty": bin_dict.get("ordered_qty", 0),
		"reserved_qty_for_production": bin_dict.get("reserved_qty_for_production", 0),
		"min_order_qty": row["min_order_qty"],
		"material_request_type": row.get("default_material_request_type"),
		"sales_order": sales_order,
		"description": row.get("description"),
		"uom": row.get("purchase_uom") or row.get("stock_uom"),
		"main_item_code": row.get("main_bom_item"),
		"from_bom": row.get("main_bom"),
	}


def get_sales_orders(self):
	bom = frappe.qb.DocType("BOM")
	pi = frappe.qb.DocType("Packed Item")
	so = frappe.qb.DocType("Sales Order")
	so_item = frappe.qb.DocType("Sales Order Item")

	open_so_subquery1 = frappe.qb.from_(bom).select(bom.name).where(bom.is_active == 1)

	open_so_subquery2 = (
		frappe.qb.from_(pi)
		.select(pi.name)
		.where(
			(pi.parent == so.name)
			& (pi.parent_item == so_item.item_code)
			& (
				ExistsCriterion(
					frappe.qb.from_(bom)
					.select(bom.name)
					.where((bom.item == pi.item_code) & (bom.is_active == 1))
				)
			)
		)
	)

	open_so_query = (
		frappe.qb.from_(so)
		.from_(so_item)
		.select(so.name, so.transaction_date, so.customer, so.base_grand_total)
		.distinct()
		.where(
			(so_item.parent == so.name)
			& (so.docstatus == 1)
			& (so.status.notin(["Stopped", "Closed"]))
			& (so.company == self.company)
			& (so_item.qty > so_item.production_plan_qty)
		)
	)

	date_field_mapper = {
		"from_date": so.transaction_date >= self.from_date,
		"to_date": so.transaction_date <= self.to_date,
		"from_delivery_date": so_item.delivery_date >= self.from_delivery_date,
		"to_delivery_date": so_item.delivery_date <= self.to_delivery_date,
	}

	for field, value in date_field_mapper.items():
		if self.get(field):
			open_so_query = open_so_query.where(value)

	for field in ("customer", "project", "sales_order_status"):
		if self.get(field):
			so_field = "status" if field == "sales_order_status" else field
			open_so_query = open_so_query.where(so[so_field] == self.get(field))

	if self.item_code and frappe.db.exists("Item", self.item_code):
		open_so_query = open_so_query.where(so_item.item_code == self.item_code)
		open_so_subquery1 = open_so_subquery1.where(
			self.get_bom_item_condition() or bom.item == so_item.item_code
		)

	open_so_query = open_so_query.where(
		ExistsCriterion(open_so_subquery1) | ExistsCriterion(open_so_subquery2)
	)

	open_so = open_so_query.run(as_dict=True)

	return open_so


@frappe.whitelist()
def get_bin_details(row, company, for_warehouse=None, all_warehouse=False):
	if isinstance(row, str):
		row = frappe._dict(json.loads(row))

	bin = frappe.qb.DocType("Bin")
	wh = frappe.qb.DocType("Warehouse")

	subquery = frappe.qb.from_(wh).select(wh.name).where(wh.company == company)

	warehouse = ""
	if not all_warehouse:
		warehouse = for_warehouse or row.get("source_warehouse") or row.get("default_warehouse")

	if warehouse:
		lft, rgt = frappe.db.get_value("Warehouse", warehouse, ["lft", "rgt"])
		subquery = subquery.where((wh.lft >= lft) & (wh.rgt <= rgt) & (wh.name == bin.warehouse))

	query = (
		frappe.qb.from_(bin)
		.select(
			bin.warehouse,
			IfNull(Sum(bin.projected_qty), 0).as_("projected_qty"),
			IfNull(Sum(bin.actual_qty), 0).as_("actual_qty"),
			IfNull(Sum(bin.ordered_qty), 0).as_("ordered_qty"),
			IfNull(Sum(bin.reserved_qty_for_production), 0).as_("reserved_qty_for_production"),
			IfNull(Sum(bin.planned_qty), 0).as_("planned_qty"),
		)
		.where((bin.item_code == row["item_code"]) & (bin.warehouse.isin(subquery)))
		.groupby(bin.item_code, bin.warehouse)
	)

	return query.run(as_dict=True)


@frappe.whitelist()
def get_so_details(sales_order):
	return frappe.db.get_value(
		"Sales Order", sales_order, ["transaction_date", "customer", "grand_total"], as_dict=1
	)


def get_warehouse_list(warehouses, expand_group=True):
	warehouse_list = []

	if isinstance(warehouses, str):
		warehouses = json.loads(warehouses)

	for row in warehouses:
		warehouse = row.get("warehouse") if isinstance(row, dict) else row
		if not warehouse:
			continue

		if expand_group:
			child_warehouses = frappe.db.get_descendants("Warehouse", warehouse)
			if child_warehouses:
				warehouse_list.extend(child_warehouses)
				continue

		warehouse_list.append(warehouse)

	return warehouse_list


def get_eligible_mrp_warehouses(company):
	return frappe.get_all(
		"Warehouse",
		filters={"company": company, "disabled": 0, "is_group": 0, "include_in_mrp": 1},
		pluck="name",
		order_by="lft asc",
	)


def validate_mrp_scope_warehouses(warehouses, company):
	if not warehouses:
		return

	warehouse_names = list(dict.fromkeys(warehouses))
	warehouse_details = frappe.get_all(
		"Warehouse",
		filters={"name": ("in", warehouse_names)},
		fields=["name", "company", "is_group", "disabled", "include_in_mrp"],
	)
	details_by_name = {row.name: row for row in warehouse_details}

	for warehouse in warehouse_names:
		details = details_by_name.get(warehouse)
		if not details:
			frappe.throw(_("Warehouse {0} does not exist.").format(warehouse))

		if details.company != company:
			frappe.throw(
				_("MRP Scope Warehouse {0} must belong to company {1}.").format(warehouse, company)
			)

		if details.is_group:
			frappe.throw(_("MRP Scope Warehouse {0} must be a ledger warehouse.").format(warehouse))

		if details.disabled:
			frappe.throw(_("MRP Scope Warehouse {0} must be enabled.").format(warehouse))

		if not details.include_in_mrp:
			frappe.throw(_("MRP Scope Warehouse {0} must have Include in MRP enabled.").format(warehouse))


def get_mrp_scope_warehouses(doc, warehouses=None, include_target_warehouse=None):
	if isinstance(doc, str):
		doc = frappe._dict(json.loads(doc))

	override_warehouses = get_warehouse_list(warehouses, expand_group=False) if warehouses else []
	if override_warehouses:
		warehouse_list = override_warehouses
		validate_mrp_scope_warehouses(warehouse_list, doc.get("company"))
	else:
		scope = doc.get("mrp_warehouse_scope") or "For Warehouse"
		if scope == "All Eligible Warehouses":
			warehouse_list = get_eligible_mrp_warehouses(doc.get("company"))
		elif scope == "Selected Warehouses":
			selected_warehouses = doc.get("warehouses") or []
			if not selected_warehouses:
				frappe.throw(_("Please select at least one MRP Scope Warehouse."))
			warehouse_list = get_warehouse_list(selected_warehouses, expand_group=False)
			validate_mrp_scope_warehouses(warehouse_list, doc.get("company"))
		else:
			warehouse_list = [doc.get("for_warehouse")] if doc.get("for_warehouse") else []

	if include_target_warehouse:
		warehouse_list.append(include_target_warehouse)

	unique_warehouses = []
	seen = set()
	for warehouse in warehouse_list:
		if warehouse and warehouse not in seen:
			seen.add(warehouse)
			unique_warehouses.append(warehouse)

	return unique_warehouses


def get_bin_details_for_warehouse_scope(row, company, warehouses=None, for_warehouse=None):
	if warehouses:
		bin = frappe.qb.DocType("Bin")
		warehouse_list = get_warehouse_list(warehouses)
		if not warehouse_list:
			return []

		query = (
			frappe.qb.from_(bin)
			.select(
				bin.warehouse,
				IfNull(Sum(bin.projected_qty), 0).as_("projected_qty"),
				IfNull(Sum(bin.actual_qty), 0).as_("actual_qty"),
				IfNull(Sum(bin.ordered_qty), 0).as_("ordered_qty"),
				IfNull(Sum(bin.reserved_qty_for_production), 0).as_("reserved_qty_for_production"),
				IfNull(Sum(bin.planned_qty), 0).as_("planned_qty"),
			)
			.where((bin.item_code == row["item_code"]) & (bin.warehouse.isin(warehouse_list)))
			.groupby(bin.item_code, bin.warehouse)
		)
		return query.run(as_dict=True)

	return get_bin_details(row, company, for_warehouse=for_warehouse)


@frappe.whitelist()
def get_items_for_material_requests(doc, warehouses=None, get_parent_warehouse_data=None):
	if isinstance(doc, str):
		doc = frappe._dict(json.loads(doc))

	has_warehouse_override = bool(get_warehouse_list(warehouses, expand_group=False)) if warehouses else False
	has_explicit_mrp_scope = (doc.get("mrp_warehouse_scope") or "For Warehouse") in (
		"All Eligible Warehouses",
		"Selected Warehouses",
	)
	warehouses = get_mrp_scope_warehouses(doc, warehouses, include_target_warehouse=doc.get("for_warehouse"))

	if (
		doc.get("for_warehouse")
		and not get_parent_warehouse_data
		and doc.get("for_warehouse") in warehouses
	):
		warehouses.remove(doc.get("for_warehouse"))

	doc["mr_items"] = []

	po_items = doc.get("po_items") if doc.get("po_items") else doc.get("items")

	if doc.get("sub_assembly_items"):
		for sa_row in doc.sub_assembly_items:
			sa_row = frappe._dict(sa_row)
			if sa_row.type_of_manufacturing == "Material Request":
				po_items.append(
					frappe._dict(
						{
							"item_code": sa_row.production_item,
							"required_qty": sa_row.qty,
							"include_exploded_items": 0,
						}
					)
				)

	# Check for empty table or empty rows
	if not po_items or not [row.get("item_code") for row in po_items if row.get("item_code")]:
		frappe.throw(
			_("Items to Manufacture are required to pull the Raw Materials associated with it."),
			title=_("Items Required"),
		)

	company = doc.get("company")
	ignore_existing_ordered_qty = doc.get("ignore_existing_ordered_qty")
	include_safety_stock = doc.get("include_safety_stock")

	use_operation_phased_netting = cint(ignore_existing_ordered_qty) and (
		not doc.get("skip_available_sub_assembly_item") or not doc.get("sub_assembly_items")
	)
	if use_operation_phased_netting:
		mr_items = get_operation_phased_material_request_items(
			doc,
			po_items,
			company,
			include_safety_stock,
			warehouses=warehouses,
		)

		if (
			ignore_existing_ordered_qty
			or get_parent_warehouse_data
			or has_explicit_mrp_scope
			or has_warehouse_override
		) and warehouses:
			new_mr_items = []
			for item in mr_items:
				get_materials_from_other_locations(item, warehouses, new_mr_items, company)

			mr_items = new_mr_items

		if not mr_items:
			to_enable = frappe.bold(_("Ignore Existing Projected Quantity"))
			warehouse = frappe.bold(doc.get("for_warehouse"))
			message = (
				_(
					"As there are sufficient raw materials, Material Request is not required for Warehouse {0}."
				).format(warehouse)
				+ "<br><br>"
			)
			message += _("If you still want to proceed, please enable {0}.").format(to_enable)

			frappe.msgprint(message, title=_("Note"))

		return mr_items

	so_item_details = frappe._dict()
	existing_sub_assembly_items = set()

	sub_assembly_items = defaultdict(int)
	if doc.get("skip_available_sub_assembly_item") and doc.get("sub_assembly_items"):
		for d in doc.get("sub_assembly_items"):
			sub_assembly_items[
				(d.get("production_item"), d.get("bom_no"), d.get("type_of_manufacturing"))
			] += d.get("qty")
		sub_assembly_items = {k[:2]: v for k, v in sub_assembly_items.items()}

	for data in po_items:
		if not data.get("include_exploded_items") and doc.get("sub_assembly_items"):
			data["include_exploded_items"] = 1

		planned_qty = data.get("required_qty") or data.get("planned_qty")
		ignore_existing_ordered_qty = data.get("ignore_existing_ordered_qty") or ignore_existing_ordered_qty
		warehouse = doc.get("for_warehouse")

		item_details = {}
		if data.get("bom") or data.get("bom_no"):
			if data.get("required_qty"):
				bom_no = data.get("bom")
				include_non_stock_items = 1
				include_subcontracted_items = 1 if data.get("include_exploded_items") else 0
			else:
				bom_no = data.get("bom_no")
				include_subcontracted_items = doc.get("include_subcontracted_items")
				include_non_stock_items = doc.get("include_non_stock_items")

			if not planned_qty:
				frappe.throw(_("For row {0}: Enter Planned Qty").format(data.get("idx")))

			if bom_no:
				if (
					data.get("include_exploded_items")
					and doc.get("skip_available_sub_assembly_item")
					and doc.get("sub_assembly_items")
				):
					item_details = get_raw_materials_of_sub_assembly_items(
						existing_sub_assembly_items,
						item_details,
						company,
						bom_no,
						include_non_stock_items,
						sub_assembly_items,
						planned_qty=planned_qty,
					)
				elif data.get("include_exploded_items") and include_subcontracted_items:
					# fetch exploded items from BOM
					item_details = get_exploded_items(
						item_details,
						company,
						bom_no,
						include_non_stock_items,
						planned_qty=planned_qty,
						doc=doc,
					)
				else:
					item_details = get_subitems(
						doc,
						data,
						item_details,
						bom_no,
						company,
						include_non_stock_items,
						include_subcontracted_items,
						1,
						planned_qty=planned_qty,
					)
		elif data.get("item_code"):
			item_master = frappe.get_doc("Item", data["item_code"]).as_dict()
			purchase_uom = item_master.purchase_uom or item_master.stock_uom
			conversion_factor = (
				get_uom_conversion_factor(item_master.name, purchase_uom) if item_master.purchase_uom else 1.0
			)

			item_details[item_master.item_code] = frappe._dict(
				{
					"item_name": item_master.item_name,
					"default_bom": doc.bom,
					"purchase_uom": purchase_uom,
					"default_warehouse": item_master.default_warehouse,
					"min_order_qty": item_master.min_order_qty,
					"default_material_request_type": item_master.default_material_request_type,
					"qty": planned_qty or 1,
					"is_sub_contracted": item_master.is_sub_contracted_item,
					"item_code": item_master.name,
					"description": item_master.description,
					"stock_uom": item_master.stock_uom,
					"conversion_factor": conversion_factor,
					"safety_stock": item_master.safety_stock,
				}
			)

		sales_order = data.get("sales_order")
		qty_precision = frappe.get_precision("Material Request Plan Item", "quantity")

		for key, details in item_details.items():
			details.qty = flt(details.qty, qty_precision)
			so_item_details.setdefault(sales_order, frappe._dict())
			if key in so_item_details.get(sales_order, {}):
				so_item_details[sales_order][key]["qty"] = so_item_details[sales_order][key].get(
					"qty", 0
				) + flt(details.qty)
			else:
				so_item_details[sales_order][key] = details

	mr_items = []
	consumed_qty = defaultdict(float)

	for sales_order in so_item_details:
		item_dict = so_item_details[sales_order]
		for details in item_dict.values():
			warehouse = warehouse or details.get("source_warehouse") or details.get("default_warehouse")
			bin_dict = get_bin_details(details, doc.company, warehouse)
			bin_dict = bin_dict[0] if bin_dict else {}

			if details.qty > 0:
				items = get_material_request_items(
					doc,
					details,
					sales_order,
					company,
					ignore_existing_ordered_qty,
					include_safety_stock,
					warehouse,
					bin_dict,
					consumed_qty,
				)
				if items:
					mr_items.append(items)

	if (
		ignore_existing_ordered_qty
		or get_parent_warehouse_data
		or has_explicit_mrp_scope
		or has_warehouse_override
	) and warehouses:
		new_mr_items = []
		for item in mr_items:
			get_materials_from_other_locations(item, warehouses, new_mr_items, company)

		mr_items = new_mr_items

	if not mr_items:
		to_enable = frappe.bold(_("Ignore Existing Projected Quantity"))
		warehouse = frappe.bold(doc.get("for_warehouse"))
		message = (
			_(
				"As there are sufficient raw materials, Material Request is not required for Warehouse {0}."
			).format(warehouse)
			+ "<br><br>"
		)
		message += _("If you still want to proceed, please enable {0}.").format(to_enable)

		frappe.msgprint(message, title=_("Note"))

	return mr_items


def get_materials_from_other_locations(item, warehouses, new_mr_items, company):
	from erpnext.stock.doctype.pick_list.pick_list import get_available_item_locations

	precision = frappe.get_precision("Material Request Plan Item", "quantity")
	if flt(item.get("quantity"), precision) <= 0:
		if item.get("required_at") or item.get("requirement_event_trace"):
			new_mr_items.append(item)
		return

	stock_uom, purchase_uom = frappe.db.get_value(
		"Item", item.get("item_code"), ["stock_uom", "purchase_uom"]
	)

	locations = get_available_item_locations(
		item.get("item_code"),
		warehouses,
		item.get("quantity") * item.get("conversion_factor"),
		company,
		ignore_validation=True,
	)

	required_qty = item.get("quantity")
	if item.get("conversion_factor") and item.get("purchase_uom") != item.get("stock_uom"):
		# Convert qty to stock UOM
		required_qty = required_qty * item.get("conversion_factor")

	# get available material by transferring to production warehouse
	for d in locations:
		if required_qty <= 0:
			return

		new_dict = copy.deepcopy(item)
		quantity = required_qty if d.get("qty") > required_qty else d.get("qty")

		new_dict.update(
			{
				"quantity": quantity,
				"material_request_type": "Material Transfer",
				"uom": new_dict.get("stock_uom"),  # internal transfer should be in stock UOM
				"from_warehouse": d.get("warehouse"),
				"conversion_factor": 1.0,
			}
		)

		required_qty -= quantity
		new_mr_items.append(new_dict)

	# raise purchase request for remaining qty

	if flt(required_qty, precision) > 0:
		required_qty = required_qty

		if frappe.db.get_value("UOM", purchase_uom, "must_be_whole_number"):
			required_qty = ceil(required_qty)

		item["quantity"] = required_qty / item.get("conversion_factor")

		new_mr_items.append(item)


@frappe.whitelist()
def get_item_data(item_code):
	item_details = get_item_details(item_code)

	return {
		"bom_no": item_details.get("bom_no"),
		"stock_uom": item_details.get("stock_uom"),
		"description": item_details.get("description"),
	}


def get_sub_assembly_items(
	sub_assembly_items,
	bin_details,
	bom_no,
	bom_data,
	to_produce_qty,
	company,
	warehouse=None,
	warehouses=None,
	indent=0,
	skip_available_sub_assembly_item=False,
):
	data = get_bom_children(parent=bom_no)
	precision = frappe.get_precision("Production Plan Sub Assembly Item", "qty")
	for d in data:
		if d.expandable:
			parent_item_code = frappe.get_cached_value("BOM", bom_no, "item")
			stock_qty = (d.stock_qty / d.parent_bom_qty) * flt(to_produce_qty)
			required_qty = stock_qty

			if skip_available_sub_assembly_item and d.item_code not in sub_assembly_items:
				bin_details.setdefault(
					d.item_code,
					get_bin_details_for_warehouse_scope(d, company, warehouses=warehouses, for_warehouse=warehouse),
				)

				for _bin_dict in bin_details[d.item_code]:
					_bin_dict.original_projected_qty = _bin_dict.projected_qty
					if _bin_dict.original_projected_qty > 0:
						if _bin_dict.original_projected_qty >= stock_qty:
							_bin_dict.original_projected_qty -= stock_qty
							stock_qty = 0
							continue
						else:
							stock_qty = stock_qty - _bin_dict.original_projected_qty
							sub_assembly_items.append(d.item_code)
			elif warehouse or warehouses:
				bin_details.setdefault(
					d.item_code,
					get_bin_details_for_warehouse_scope(d, company, warehouses=warehouses, for_warehouse=warehouse),
				)

			stock_rows = bin_details.get(d.item_code) or []
			total_actual_qty = sum(flt(row.get("actual_qty", 0)) for row in stock_rows)
			total_projected_qty = sum(flt(row.get("projected_qty", 0)) for row in stock_rows)

			if not d.is_phantom_item:
				bom_data.append(
					frappe._dict(
						{
							"actual_qty": total_actual_qty,
							"parent_item_code": parent_item_code,
							"description": d.description,
							"production_item": d.item_code,
							"item_name": d.item_name,
							"stock_uom": d.stock_uom,
							"uom": d.stock_uom,
							"bom_no": d.value,
							"is_sub_contracted_item": d.is_sub_contracted_item,
							"bom_level": indent,
							"indent": indent,
							"stock_qty": flt(stock_qty, precision),
							"required_qty": flt(required_qty, precision),
							"projected_qty": total_projected_qty,
							"main_bom": bom_no,
						}
					)
				)

			if d.value:
				get_sub_assembly_items(
					sub_assembly_items,
					bin_details,
					d.value,
					bom_data,
					stock_qty,
					company,
					warehouse,
					warehouses,
					indent=indent + 1,
					skip_available_sub_assembly_item=skip_available_sub_assembly_item,
				)


def set_default_warehouses(row, default_warehouses):
	for field in ["wip_warehouse", "fg_warehouse", "scrap_warehouse"]:
		if not row.get(field):
			row[field] = default_warehouses.get(field)


def get_reserved_qty_for_production_plan(item_code, warehouse):
	from erpnext.manufacturing.doctype.work_order.work_order import get_reserved_qty_for_production

	table = frappe.qb.DocType("Production Plan")
	child = frappe.qb.DocType("Material Request Plan Item")

	non_completed_production_plans = get_non_completed_production_plans()

	query = (
		frappe.qb.from_(table)
		.inner_join(child)
		.on(table.name == child.parent)
		.select(
			Sum(
				Case().when(child.quantity == 0, child.required_bom_qty).else_(child.quantity)
				* child.conversion_factor
			)
		)
		.where(
			(table.docstatus == 1)
			& (child.item_code == item_code)
			& (child.warehouse == warehouse)
			& (table.status.notin(["Completed", "Closed"]))
		)
	)

	if non_completed_production_plans:
		query = query.where(table.name.isin(non_completed_production_plans))

	query = query.run()

	if not query or query[0][0] is None:
		return None

	reserved_qty_for_production_plan = flt(query[0][0])

	reserved_qty_for_production = flt(
		get_reserved_qty_for_production(
			item_code, warehouse, non_completed_production_plans, check_production_plan=True
		)
	)

	if reserved_qty_for_production > reserved_qty_for_production_plan:
		return 0.0

	return reserved_qty_for_production_plan - reserved_qty_for_production


def get_non_completed_production_plans():
	table = frappe.qb.DocType("Production Plan")

	return (
		frappe.qb.from_(table)
		.select(table.name)
		.distinct()
		.where((table.docstatus == 1) & (table.status.notin(["Completed", "Closed"])))
	).run(pluck="name")


def get_raw_materials_of_sub_assembly_items(
	existing_sub_assembly_items,
	item_details,
	company,
	bom_no,
	include_non_stock_items,
	sub_assembly_items,
	planned_qty=1,
):
	bei = frappe.qb.DocType("BOM Item")
	bom = frappe.qb.DocType("BOM")
	item = frappe.qb.DocType("Item")
	item_default = frappe.qb.DocType("Item Default")
	item_uom = frappe.qb.DocType("UOM Conversion Detail")

	query = (
		frappe.qb.from_(bei)
		.join(bom)
		.on(bom.name == bei.parent)
		.join(item)
		.on(item.name == bei.item_code)
		.left_join(item_default)
		.on((item_default.parent == item.name) & (item_default.company == company))
		.left_join(item_uom)
		.on((item.name == item_uom.parent) & (item_uom.uom == item.purchase_uom))
		.select(
			(IfNull(Sum(bei.stock_qty / IfNull(bom.quantity, 1)), 0) * planned_qty).as_("qty"),
			item.item_name,
			item.name.as_("item_code"),
			bei.description,
			bei.stock_uom,
			bei.is_phantom_item,
			bei.bom_no,
			item.min_order_qty,
			bei.source_warehouse,
			item.default_material_request_type,
			item.min_order_qty,
			item_default.default_warehouse,
			item.purchase_uom,
			item_uom.conversion_factor,
			item.safety_stock,
			bom.item.as_("main_bom_item"),
			bom.name.as_("main_bom"),
		)
		.where(
			(bei.docstatus == 1)
			& (bei.is_sub_assembly_item == 0)
			& (bom.name == bom_no)
			& (
				(item.is_stock_item.isin([0, 1]) if include_non_stock_items else item.is_stock_item == 1)
				| (bei.is_phantom_item == 1)
			)
		)
		.groupby(
			bei.item_code,
			item.name,
			item.item_name,
			bei.description,
			bei.stock_uom,
			bei.is_phantom_item,
			bei.bom_no,
			item.min_order_qty,
			bei.source_warehouse,
			item.default_material_request_type,
			item_default.default_warehouse,
			item.purchase_uom,
			item_uom.conversion_factor,
			item.safety_stock,
			bom.item,
			bom.name,
		)
	)

	for item in query.run(as_dict=True):
		key = (item.item_code, item.bom_no)
		existing_key = (item.item_code, item.bom_no or item.main_bom)

		if item.bom_no and not item.is_phantom_item and key not in sub_assembly_items:
			continue

		if not item.is_phantom_item and existing_key in existing_sub_assembly_items:
			continue

		if item.bom_no:
			recursion_qty = flt(item.get("qty")) if item.is_phantom_item else flt(sub_assembly_items[key])
			get_raw_materials_of_sub_assembly_items(
				existing_sub_assembly_items,
				item_details,
				company,
				item.bom_no,
				include_non_stock_items,
				sub_assembly_items,
				planned_qty=recursion_qty,
			)
			if not item.is_phantom_item:
				existing_sub_assembly_items.add(existing_key)
		else:
			if not item.conversion_factor and item.purchase_uom:
				item.conversion_factor = get_uom_conversion_factor(item.item_code, item.purchase_uom)

			if details := item_details.get((item.get("item_code"), item.get("main_bom"))):
				details.qty += item.get("qty")
			else:
				item_details.setdefault((item.get("item_code"), item.get("main_bom")), item)

	return item_details


@frappe.whitelist()
def sales_order_query(doctype=None, txt=None, searchfield=None, start=None, page_len=None, filters=None):
	frappe.has_permission("Production Plan", throw=True)

	if not filters:
		filters = {}

	so_table = frappe.qb.DocType("Sales Order")
	table = frappe.qb.DocType("Sales Order Item")

	query = (
		frappe.qb.from_(so_table)
		.join(table)
		.on(table.parent == so_table.name)
		.select(table.parent)
		.distinct()
		.where((table.qty > table.production_plan_qty) & (table.docstatus == 1))
	)

	if filters.get("company"):
		query = query.where(so_table.company == filters.get("company"))

	if filters.get("sales_orders"):
		query = query.where(so_table.name.isin(filters.get("sales_orders")))

	if filters.get("item_code"):
		query = query.where(table.item_code == filters.get("item_code"))

	if txt:
		query = query.where(table.parent.like(f"%{txt}%"))

	if page_len:
		query = query.limit(page_len)

	if start:
		query = query.offset(start)

	return query.run()


def get_reserved_qty_for_sub_assembly(item_code, warehouse):
	table = frappe.qb.DocType("Production Plan")
	child = frappe.qb.DocType("Production Plan Sub Assembly Item")

	query = (
		frappe.qb.from_(table)
		.inner_join(child)
		.on(table.name == child.parent)
		.select(
			Sum(
				Case().when(child.qty > 0, child.qty).else_(child.required_qty)
				- IfNull(child.wo_produced_qty, 0)
			)
		)
		.where(
			(table.docstatus == 1)
			& (child.production_item == item_code)
			& (child.fg_warehouse == warehouse)
			& (table.status.notin(["Completed", "Closed"]))
		)
	)

	query = query.run()

	if not query or query[0][0] is None:
		return None

	qty = flt(query[0][0])
	return qty if qty > 0 else 0.0


@frappe.whitelist()
def make_stock_reservation_entries(doc, items=None, table_name=None, notify=False):
	if isinstance(doc, str):
		doc = parse_json(doc)
		doc = frappe.get_doc("Production Plan", doc.get("name"))

	if items and isinstance(items, str):
		items = parse_json(items)

	mapper = {
		"sub_assembly_items": {
			"table_name": "sub_assembly_items",
			"qty_field": "required_qty",
			"warehouse_field": "fg_warehouse",
		},
		"mr_items": {
			"table_name": "mr_items",
			"qty_field": "required_bom_qty",
			"warehouse_field": "warehouse",
		},
	}

	for child_table_name in mapper:
		if table_name and table_name != child_table_name:
			continue

		sre = StockReservation(doc, items=items, kwargs=mapper[child_table_name], notify=notify)
		if doc.docstatus == 1:
			sre_created = sre.make_stock_reservation_entries()
			if sre_created:
				frappe.msgprint(_("Stock Reservation Entries Created"), alert=True)
		elif doc.docstatus == 2:
			sre.cancel_stock_reservation_entries()

	doc.reload()


@frappe.whitelist()
def cancel_stock_reservation_entries(doc, sre_list):
	if isinstance(doc, str):
		doc = parse_json(doc)
		doc = frappe.get_doc("Production Plan", doc.get("name"))

	sre = StockReservation(doc)
	sre.cancel_stock_reservation_entries(sre_list)

	doc.reload()
