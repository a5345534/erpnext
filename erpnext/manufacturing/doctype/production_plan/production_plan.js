// Copyright (c) 2017, Frappe Technologies Pvt. Ltd. and contributors
// For license information, please see license.txt

const production_plan_mrp_gantt_adapter = {
	required_libs: [
		"assets/frappe/node_modules/frappe-gantt/dist/frappe-gantt.css",
		"assets/frappe/node_modules/frappe-gantt/dist/frappe-gantt.min.js",
	],

	view_modes: ["Quarter Day", "Day", "Week"],

	make_gantt(frm, chart, tasks) {
		return new Gantt(chart, tasks, {
			bar_height: 26,
			bar_corner_radius: 3,
			padding: 16,
			view_mode: frm.mrp_gantt_view_mode,
			view_modes: this.view_modes,
			date_format: "YYYY-MM-DD HH:mm:ss",
			popup_trigger: "click",
			custom_popup_html: (task) => frm.events.get_mrp_gantt_popup_html(task),
		});
	},

	enhance(gantt) {
		this.apply_readonly_guards(gantt?.$container);
		this.bind_hover_time_cursor(gantt);
	},

	apply_readonly_guards(container) {
		if (!container || container.dataset.mrpReadonlyBound) {
			return;
		}

		container.dataset.mrpReadonlyBound = "1";
		container.addEventListener(
			"mousedown",
			(event) => {
				if (event.target.closest(".bar-wrapper, .handle")) {
					event.stopImmediatePropagation();
				}
			},
			true
		);
	},

	bind_hover_time_cursor(gantt) {
		if (!gantt?.$svg || !gantt?.$container || gantt.$container.dataset.mrpTimeCursorBound) {
			return;
		}

		gantt.$container.dataset.mrpTimeCursorBound = "1";
		const line = document.createElementNS("http://www.w3.org/2000/svg", "line");
		line.setAttribute("class", "mrp-gantt-hover-line");
		line.setAttribute("y1", 0);
		line.setAttribute("y2", gantt.$svg.getAttribute("height") || 0);
		line.style.display = "none";
		(gantt.layers?.details || gantt.$svg).appendChild(line);

		const label = document.createElement("div");
		label.className = "mrp-gantt-hover-label";
		gantt.$container.appendChild(label);

		const hide_cursor = () => {
			line.style.display = "none";
			label.style.display = "none";
		};

		gantt.$svg.addEventListener("mousemove", (event) => {
			const x = this.get_svg_x(gantt.$svg, event);
			if (x == null) {
				hide_cursor();
				return;
			}

			const bounded_x = this.clamp_x(gantt, x);
			const hover_datetime = this.get_datetime_for_x(gantt, bounded_x);
			line.setAttribute("x1", bounded_x);
			line.setAttribute("x2", bounded_x);
			line.setAttribute("y2", gantt.$svg.getAttribute("height") || 0);
			line.style.display = "block";

			label.textContent = this.format_datetime(hover_datetime, gantt.options.view_mode);
			label.style.left = `${Math.max(4, bounded_x - gantt.$container.scrollLeft + 8)}px`;
			label.style.display = "block";
		});

		gantt.$container.addEventListener("mouseleave", hide_cursor);
	},

	get_svg_x(svg, event) {
		const matrix = svg.getScreenCTM();
		if (!matrix) {
			return null;
		}

		const point = svg.createSVGPoint();
		point.x = event.clientX;
		point.y = event.clientY;
		return point.matrixTransform(matrix.inverse()).x;
	},

	clamp_x(gantt, x) {
		const max_x = (gantt.dates?.length || 0) * gantt.options.column_width;
		return Math.min(Math.max(0, x), max_x);
	},

	get_datetime_for_x(gantt, x) {
		const hours = (x / gantt.options.column_width) * gantt.options.step;
		return moment(gantt.gantt_start).add(hours, "hours");
	},

	format_datetime(datetime, view_mode) {
		if (view_mode === "Week") {
			return datetime.format("YYYY-MM-DD");
		}

		return datetime.format("YYYY-MM-DD HH:mm");
	},
};

frappe.ui.form.on("Production Plan", {
	before_save(frm) {
		// preserve temporary names on production plan item to re-link sub-assembly items
		frm.doc.po_items.forEach((item) => {
			item.temporary_name = item.name;
		});
	},

	hide_reserve_stock_button(frm) {
		frm.toggle_display("reserve_stock", false);
		if (frm.doc.__onload?.enable_stock_reservation) {
			frm.toggle_display("reserve_stock", true);
		}
	},

	setup(frm) {
		frm.trigger("setup_queries");
		frm.trigger("toggle_mrp_scope_fields");

		frm.custom_make_buttons = {
			"Work Order": "Work Order / Subcontract PO",
			"Material Request": "Material Request",
		};

		frm.set_df_property("sub_assembly_items", "cannot_add_rows", true);
		frm.set_df_property("mr_items", "cannot_add_rows", true);
		if (frm.fields_dict.mrp_work_order_proposals) {
			frm.set_df_property("mrp_work_order_proposals", "cannot_add_rows", true);
		}
		if (frm.fields_dict.mrp_operation_proposals) {
			frm.set_df_property("mrp_operation_proposals", "cannot_add_rows", true);
		}
	},

	setup_queries(frm) {
		const set_table_query = (table_fieldname, fieldname, get_query) => {
			const table_field = frm.fields_dict[table_fieldname];
			if (!table_field) {
				return;
			}

			if (table_field.grid) {
				const grid_field = table_field.grid.get_field(fieldname);
				if (grid_field) {
					grid_field.get_query = get_query;
				}
				return;
			}

			if (table_field.df?.fieldtype === "Table MultiSelect") {
				table_field.get_query = get_query;
				table_field.df.get_query = get_query;
			}
		};

		set_table_query("sales_orders", "sales_order", () => {
			return {
				query: "erpnext.manufacturing.doctype.production_plan.production_plan.sales_order_query",
				filters: {
					company: frm.doc.company,
					item_code: frm.doc.item_code,
				},
			};
		});

		frm.set_query("for_warehouse", function (doc) {
			return {
				filters: {
					company: doc.company,
					is_group: 0,
				},
			};
		});

		frm.set_query("sub_assembly_warehouse", function (doc) {
			return {
				filters: {
					company: doc.company,
				},
			};
		});

		set_table_query("warehouses", "warehouse", (doc) => {
			return {
				filters: {
					company: doc.company,
					is_group: 0,
					include_in_mrp: 1,
				},
			};
		});

		set_table_query("material_requests", "material_request", function () {
			return {
				filters: {
					material_request_type: "Manufacture",
					docstatus: 1,
					status: ["!=", "Stopped"],
				},
			};
		});

		set_table_query("po_items", "item_code", (doc, cdt, cdn) => {
			return {
				query: "erpnext.controllers.queries.item_query",
				filters: {
					is_stock_item: 1,
				},
			};
		});

		set_table_query("po_items", "bom_no", (doc, cdt, cdn) => {
			var d = locals[cdt][cdn];
			if (d.item_code) {
				return {
					query: "erpnext.controllers.queries.bom",
					filters: { item: d.item_code, docstatus: 1 },
				};
			} else frappe.msgprint(__("Please enter Item first"));
		});

		set_table_query("mr_items", "warehouse", (doc) => {
			return {
				filters: {
					company: doc.company,
				},
			};
		});

		set_table_query("po_items", "warehouse", (doc) => {
			return {
				filters: {
					company: doc.company,
				},
			};
		});
	},

	refresh(frm) {
		frm.trigger("toggle_mrp_scope_fields");

		if (frm.doc.docstatus === 1) {
			frm.trigger("show_progress");

			frm.add_custom_button(
				__("Production Plan Summary"),
				() => {
					frappe.set_route("query-report", "Production Plan Summary", {
						production_plan: frm.doc.name,
					});
				},
				__("View")
			);

			let has_create_buttons = false;

			if (frm.doc.status !== "Completed") {
				if (frm.doc.status === "Closed") {
					frm.add_custom_button(
						__("Re-open"),
						function () {
							frm.events.close_open_production_plan(frm, false);
						},
						__("Status")
					);
				} else {
					frm.add_custom_button(
						__("Close"),
						function () {
							frm.events.close_open_production_plan(frm, true);
						},
						__("Status")
					);
				}

				let items = frm.events.get_items_for_work_order(frm);

				if (items?.length && frm.doc.status !== "Closed") {
					frm.add_custom_button(
						__("Work Order / Subcontract PO"),
						() => {
							frm.trigger("make_work_order");
						},
						__("Create")
					);
					has_create_buttons = true;
				}

				if (
					frm.doc.mr_items &&
					frm.doc.mr_items.length &&
					!["Material Requested", "Closed"].includes(frm.doc.status)
				) {
					frm.add_custom_button(
						__("Material Request"),
						() => {
							frm.trigger("make_material_request");
						},
						__("Create")
					);
					has_create_buttons = true;
				}
			}

			if (has_create_buttons && frm.doc.status !== "Closed") {
				frm.page.set_inner_btn_group_as_primary(__("Create"));
			}
		}

		frm.trigger("material_requirement");
		frm.trigger("hide_reserve_stock_button");
		frm.trigger("setup_stock_reservation_for_sub_assembly");
		frm.trigger("setup_stock_reservation_for_raw_materials");

		const projected_qty_formula = ` <table class="table table-bordered" style="background-color: var(--scrollbar-track-color);">
			<tr><td style="padding-left:25px">
				<div>
				<h3 style="text-decoration: underline;">
					<a href = "https://erpnext.com/docs/user/manual/en/stock/projected-quantity">
						${__("Projected Quantity Formula")}
					</a>
				</h3>
					<div>
						<h3 style="font-size: 13px">
							(Actual Qty + Planned Qty + Requested Qty + Ordered Qty) - (Reserved Qty + Reserved for Production + Reserved for Subcontract)
						</h3>
					</div>
					<br>
					<div>
						<ul>
							<li>
								${__("Actual Qty: Quantity available in the warehouse.")}
							</li>
							<li>
								${__("Planned Qty: Quantity, for which, Work Order has been raised, but is pending to be manufactured.")}
							</li>
							<li>
								${__("Requested Qty: Quantity requested for purchase, but not ordered.")}
							</li>
							<li>
								${__("Ordered Qty: Quantity ordered for purchase, but not received.")}
							</li>
							<li>
								${__("Reserved Qty: Quantity ordered for sale, but not delivered.")}
							</li>
							<li>
								${__("Reserved Qty for Production: Raw materials quantity to make manufacturing items.")}
							</li>
							<li>
								${__("Reserved Qty for Subcontract: Raw materials quantity to make subcontracted items.")}
							</li>
						</ul>
					</div>
				</div>
			</td></tr>
		</table>`;

		set_field_options("projected_qty_formula", projected_qty_formula);
		frm.trigger("render_mrp_gantt_review");
	},

	get_items_for_work_order(frm) {
		let items = frm.doc.po_items;
		if (frm.doc.sub_assembly_items?.length) {
			items = [...items, ...frm.doc.sub_assembly_items];
		}

		let has_items =
			items.filter((item) => {
				if (item.planned_qty) {
					return item.planned_qty > item.ordered_qty;
				} else {
					return item.qty > (item.received_qty || item.ordered_qty);
				}
			}) || [];

		return has_items;
	},

	has_unreserved_stock(frm, table, qty_field = "required_qty") {
		let has_unreserved_stock = frm.doc[table].some(
			(item) => flt(item[qty_field]) > flt(item.stock_reserved_qty)
		);

		return has_unreserved_stock;
	},

	has_reserved_stock(frm, table) {
		let has_reserved_stock = frm.doc[table].some((item) => flt(item.stock_reserved_qty) > 0);

		return has_reserved_stock;
	},

	setup_stock_reservation_for_sub_assembly(frm) {
		if (frm.doc.docstatus === 1 && frm.doc.reserve_stock) {
			if (frm.events.has_unreserved_stock(frm, "sub_assembly_items")) {
				frm.add_custom_button(
					__("Reserve for Sub-assembly"),
					() => erpnext.stock_reservation.make_entries(frm, "sub_assembly_items"),
					__("Stock Reservation")
				);
			}

			if (frm.events.has_reserved_stock(frm, "sub_assembly_items")) {
				frm.add_custom_button(
					__("Unreserve for Sub-assembly"),
					() => erpnext.stock_reservation.unreserve_stock(frm),
					__("Stock Reservation")
				);

				frm.add_custom_button(
					__("Reserved Stock for Sub-assembly"),
					() => erpnext.stock_reservation.show_reserved_stock(frm, "sub_assembly_items"),
					__("Stock Reservation")
				);
			}
		}
	},

	setup_stock_reservation_for_raw_materials(frm) {
		if (frm.doc.docstatus === 1 && frm.doc.reserve_stock) {
			if (frm.events.has_unreserved_stock(frm, "mr_items", "required_bom_qty")) {
				frm.add_custom_button(
					__("Reserve for Raw Materials"),
					() => erpnext.stock_reservation.make_entries(frm, "mr_items"),
					__("Stock Reservation")
				);
			}

			if (frm.events.has_reserved_stock(frm, "mr_items")) {
				frm.add_custom_button(
					__("Unreserve for Raw Materials"),
					() => erpnext.stock_reservation.unreserve_stock(frm),
					__("Stock Reservation")
				);

				frm.add_custom_button(
					__("Reserved Stock for Raw Materials"),
					() => erpnext.stock_reservation.show_reserved_stock(frm, "mr_items"),
					__("Stock Reservation")
				);
			}
		}
	},

	close_open_production_plan(frm, close = false) {
		frappe.call({
			method: "set_status",
			freeze: true,
			doc: frm.doc,
			args: { close: close, update_bin: true },
			callback: function () {
				frm.reload_doc();
			},
		});
	},

	make_work_order(frm) {
		frappe.call({
			method: "make_work_order",
			freeze: true,
			doc: frm.doc,
			callback: function () {
				frm.reload_doc();
			},
		});
	},

	get_mrp_proposals(frm) {
		frappe.call({
			method: "get_mrp_proposals",
			freeze: true,
			doc: frm.doc,
			callback: function () {
				frm.refresh_field("mrp_work_order_proposals");
				frm.refresh_field("mrp_operation_proposals");
				frm.trigger("render_mrp_gantt_review");
			},
		});
	},

	create_draft_work_orders_from_mrp_proposals(frm) {
		if (frm.is_new()) {
			frappe.throw(__("Save the Production Plan before creating Draft Work Orders."));
		}

		frappe.call({
			method: "create_draft_work_orders_from_mrp_proposals",
			freeze: true,
			doc: frm.doc,
			callback: function () {
				frm.reload_doc();
			},
		});
	},

	refresh_mrp_gantt(frm) {
		frm.trigger("render_mrp_gantt_review");
	},

	render_mrp_gantt_review(frm) {
		const field = frm.fields_dict.mrp_gantt_review;
		if (!field) {
			return;
		}

		frm.events.inject_mrp_gantt_styles();
		const $wrapper = field.$wrapper;
		$wrapper.html(`
			<div class="mrp-gantt-review">
				<div class="mrp-gantt-toolbar">
					<div class="mrp-gantt-summary text-muted">${__("Loading MRP Gantt...")}</div>
				</div>
				<div class="mrp-gantt-chart"></div>
			</div>
		`);

		frm.call("get_mrp_gantt_data").then((r) => {
			const payload = r.message;
			frm.mrp_gantt_payload = payload;
			frm.mrp_gantt_layers = frm.mrp_gantt_layers || {
				work_order: true,
				operation: true,
				material: true,
			};
			frm.mrp_gantt_view_mode = frm.mrp_gantt_view_mode || "Day";
			frm.events.draw_mrp_gantt(frm, payload);
		});
	},

	draw_mrp_gantt(frm, payload) {
		const field = frm.fields_dict.mrp_gantt_review;
		if (!field || !payload) {
			return;
		}

		const $wrapper = field.$wrapper.find(".mrp-gantt-review");
		const tasks = payload.tasks || [];
		frm.events.render_mrp_gantt_shell(frm, payload, tasks);

		if (!tasks.length) {
			field.$wrapper.find(".mrp-gantt-chart").html(`
				<div class="mrp-gantt-empty">
					${__("No MRP Gantt tasks found. Run Get MRP Proposals and refresh the Raw Materials plan first.")}
				</div>
			`);
			return;
		}

		frappe.require(
			production_plan_mrp_gantt_adapter.required_libs,
			() => {
				const filtered_tasks = tasks.filter((task) => frm.mrp_gantt_layers?.[task.type] !== false);
				const $chart = $wrapper.find(".mrp-gantt-chart").empty();
				if (!filtered_tasks.length) {
					$chart.html(`<div class="mrp-gantt-empty">${__("All Gantt layers are hidden.")}</div>`);
					return;
				}

				frm.mrp_gantt = production_plan_mrp_gantt_adapter.make_gantt(
					frm,
					$chart[0],
					filtered_tasks
				);
				production_plan_mrp_gantt_adapter.enhance(frm.mrp_gantt);
			}
		);
	},

	render_mrp_gantt_shell(frm, payload, tasks) {
		const field = frm.fields_dict.mrp_gantt_review;
		const summary = payload.summary || {};
		const layers = [
			["work_order", __("Work Orders"), summary.work_order_tasks || 0],
			["operation", __("Operations"), summary.operation_tasks || 0],
			["material", __("Raw Materials"), summary.material_tasks || 0],
		];
		const view_modes = [
			[production_plan_mrp_gantt_adapter.view_modes[0], __("Quarter Day")],
			[production_plan_mrp_gantt_adapter.view_modes[1], __("Day")],
			[production_plan_mrp_gantt_adapter.view_modes[2], __("Week")],
		];
		const html = `
			<div class="mrp-gantt-toolbar">
				<div class="mrp-gantt-summary">
					<span>${__("Work Orders")}: ${summary.work_order_tasks || 0}</span>
					<span>${__("Operations")}: ${summary.operation_tasks || 0}</span>
					<span>${__("Raw Materials")}: ${summary.material_tasks || 0}</span>
					${payload.mrp_run_id ? `<span>${frappe.utils.escape_html(payload.mrp_run_id)}</span>` : ""}
				</div>
				<div class="mrp-gantt-controls">
					<div class="btn-group btn-group-sm mrp-gantt-view-mode">
						${view_modes
							.map(
								([value, label]) => `
								<button class="btn btn-default ${frm.mrp_gantt_view_mode === value ? "btn-info" : ""}"
									data-view-mode="${value}">${label}</button>`
							)
							.join("")}
					</div>
					<div class="mrp-gantt-layer-controls">
						${layers
							.map(
								([layer, label, count]) => `
								<label>
									<input type="checkbox" data-layer="${layer}" ${
									frm.mrp_gantt_layers?.[layer] !== false ? "checked" : ""
								}>
									${label} (${count})
								</label>`
							)
							.join("")}
					</div>
				</div>
			</div>
			${frm.events.get_mrp_gantt_warnings_html(payload)}
			${frm.events.get_mrp_gantt_legend_html(payload.legend || [])}
			<div class="mrp-gantt-chart"></div>
		`;
		field.$wrapper.find(".mrp-gantt-review").html(html);

		field.$wrapper.find("[data-view-mode]").on("click", function () {
			frm.mrp_gantt_view_mode = $(this).data("view-mode");
			frm.events.draw_mrp_gantt(frm, payload);
		});
		field.$wrapper.find("[data-layer]").on("change", function () {
			const layer = $(this).data("layer");
			frm.mrp_gantt_layers[layer] = $(this).is(":checked");
			frm.events.draw_mrp_gantt(frm, payload);
		});
	},

	get_mrp_gantt_warnings_html(payload) {
		const warnings = payload.warnings || [];
		if (!warnings.length) {
			return "";
		}

		return `
			<div class="mrp-gantt-warnings">
				${warnings
					.map((warning) => `<div>${frappe.utils.escape_html(warning.message || warning.type)}</div>`)
					.join("")}
			</div>
		`;
	},

	get_mrp_gantt_legend_html(legend) {
		if (!legend.length) {
			return "";
		}

		return `
			<div class="mrp-gantt-legend">
				${legend
					.map(
						(entry) => `
						<span class="${frappe.utils.escape_html(entry.class || "")}">
							<i></i>${frappe.utils.escape_html(entry.label || entry.key)}
						</span>`
					)
					.join("")}
			</div>
		`;
	},

	get_mrp_gantt_popup_html(task) {
		const esc = (value) => frappe.utils.escape_html(value == null ? "" : String(value));
		const meta = task.meta || {};
			const rows = [
				[__("Type"), task.type],
				[__("Item"), meta.item_code],
				[__("Operation"), meta.operation],
				[__("BOM"), meta.bom_no],
				[__("Qty"), meta.quantity || meta.shortage_qty || meta.required_qty],
				[__("Warehouse"), meta.warehouse],
				[__("Required At"), meta.required_at],
				[__("Due At"), meta.due_at],
				[__("Procurement Start"), meta.procurement_start_at],
				[__("Release At"), meta.release_at],
				[__("Lead Time"), meta.lead_time_days ? `${meta.lead_time_days} ${__("days")}` : ""],
				[__("Lead Time Source"), meta.lead_time_source],
				[__("Status"), task.status],
				[__("Coverage"), task.coverage_status],
				[__("Timing Status"), task.schedule_timing_status || meta.schedule_timing_status],
				[__("Timing Reason"), task.late_release_reason || meta.late_release_reason],
				[__("Schedule Anchor"), meta.schedule_anchor_type],
				[__("Anchor At"), meta.schedule_anchor_at],
				[__("Anchor Source"), meta.schedule_anchor_source],
				[__("Anchor Confidence"), meta.schedule_anchor_confidence],
				[__("Earliest Start"), meta.earliest_start_at],
				[__("Confidence"), task.schedule_confidence],
				[__("Parent"), meta.parent_item_code],
			].filter((row) => row[1]);

		return `
			<div class="details-container mrp-gantt-popup">
				<div class="title">${esc(task.name)}</div>
				<div class="subtitle">${esc(task.start)} - ${esc(task.end)}</div>
				${rows.map(([label, value]) => `<div><b>${esc(label)}:</b> ${esc(value)}</div>`).join("")}
			</div>
		`;
	},

	disable_mrp_gantt_drag(container) {
		production_plan_mrp_gantt_adapter.apply_readonly_guards(container);
	},

	inject_mrp_gantt_styles() {
		if (document.getElementById("production-plan-mrp-gantt-style")) {
			return;
		}

		$(`<style id="production-plan-mrp-gantt-style">
			.mrp-gantt-review {
				border: 1px solid var(--border-color);
				border-radius: 6px;
				padding: 12px;
				margin-bottom: 16px;
				background: var(--fg-color);
			}
			.mrp-gantt-toolbar {
				display: flex;
				justify-content: space-between;
				align-items: center;
				gap: 12px;
				flex-wrap: wrap;
				margin-bottom: 10px;
			}
			.mrp-gantt-summary,
			.mrp-gantt-controls,
			.mrp-gantt-layer-controls,
			.mrp-gantt-legend {
				display: flex;
				align-items: center;
				gap: 10px;
				flex-wrap: wrap;
			}
			.mrp-gantt-layer-controls label {
				display: inline-flex;
				align-items: center;
				gap: 4px;
				margin: 0;
				font-size: 12px;
				white-space: nowrap;
			}
			.mrp-gantt-chart {
				min-height: 260px;
				overflow: auto;
				border-top: 1px solid var(--border-color);
				padding-top: 8px;
			}
			.mrp-gantt-empty,
			.mrp-gantt-warnings {
				padding: 10px 12px;
				background: var(--control-bg);
				border: 1px solid var(--border-color);
				border-radius: 4px;
				margin-bottom: 10px;
			}
			.mrp-gantt-warnings {
				color: var(--text-on-orange);
				background: var(--bg-orange);
			}
			.mrp-gantt-legend {
				margin-bottom: 10px;
				font-size: 12px;
			}
			.mrp-gantt-legend span {
				display: inline-flex;
				align-items: center;
				gap: 5px;
			}
			.mrp-gantt-legend i {
				display: inline-block;
				width: 10px;
				height: 10px;
				border-radius: 2px;
				background: var(--gray-500);
				border: 2px solid transparent;
				box-sizing: border-box;
			}
			.mrp-gantt-review .handle {
				display: none;
			}
			.gantt .bar-wrapper.mrp-gantt-work-order .bar,
			.mrp-gantt-legend .mrp-gantt-work-order i { fill: #3b82f6; background: #3b82f6; }
			.gantt .bar-wrapper.mrp-gantt-operation .bar,
			.mrp-gantt-legend .mrp-gantt-operation i { fill: #14b8a6; background: #14b8a6; }
			.gantt .bar-wrapper.mrp-gantt-material .bar,
			.mrp-gantt-legend .mrp-gantt-material i { fill: #f59e0b; background: #f59e0b; }
			.gantt .bar-wrapper.coverage-shortage .bar {
				stroke: #ef4444;
				stroke-width: 3px;
			}
			.mrp-gantt-legend .coverage-shortage i {
				background: transparent;
				border-color: #ef4444;
			}
			.gantt .bar-wrapper.coverage-covered .bar {
				stroke: #22c55e;
				stroke-width: 2px;
			}
			.mrp-gantt-legend .coverage-covered i {
				background: transparent;
				border-color: #22c55e;
			}
			.gantt .bar-wrapper.coverage-late-supply .bar {
				stroke: #f97316;
				stroke-width: 3px;
				stroke-dasharray: 5 3;
			}
			.mrp-gantt-legend .coverage-late-supply i {
				background: transparent;
				border-color: #f97316;
				border-style: dashed;
			}
			.gantt .bar-wrapper.status-converted .bar {
				opacity: 0.72;
			}
			.mrp-gantt-legend .status-converted i { fill: #8b5cf6; background: #8b5cf6; }
			.gantt .bar-wrapper.confidence-bom-node-start-conservative .bar {
				fill-opacity: 0.78;
			}
			.gantt .bar-wrapper.confidence-exact-operation .bar {
				fill-opacity: 1;
			}
			.gantt .mrp-gantt-hover-line {
				stroke: var(--blue-500, #2563eb);
				stroke-width: 1.5px;
				stroke-dasharray: 4 3;
				pointer-events: none;
			}
			.mrp-gantt-hover-label {
				position: absolute;
				top: 6px;
				display: none;
				padding: 2px 6px;
				border: 1px solid var(--border-color);
				border-radius: 4px;
				background: var(--fg-color);
				box-shadow: var(--shadow-sm, 0 1px 3px rgba(0, 0, 0, 0.12));
				color: var(--text-color);
				font-size: 11px;
				line-height: 1.4;
				white-space: nowrap;
				pointer-events: none;
				z-index: 2;
			}
			.mrp-gantt-popup .subtitle {
				margin-bottom: 8px;
				color: var(--text-muted);
			}
		</style>`).appendTo("head");
	},

	make_material_request(frm) {
		frappe.confirm(
			__("Do you want to submit the material request"),
			function () {
				frm.events.create_material_request(frm, 1);
			},
			function () {
				frm.events.create_material_request(frm, 0);
			}
		);
	},

	create_material_request(frm, submit) {
		frm.doc.submit_material_request = submit;

		frappe.call({
			method: "make_material_request",
			freeze: true,
			doc: frm.doc,
			callback: function (r) {
				frm.reload_doc();
			},
		});
	},

	get_sales_orders(frm) {
		frappe.call({
			method: "get_open_sales_orders",
			doc: frm.doc,
			callback: function (r) {
				refresh_field("sales_orders");
			},
		});
	},

	get_material_request(frm) {
		frappe.call({
			method: "get_pending_material_requests",
			doc: frm.doc,
			callback: function () {
				refresh_field("material_requests");
			},
		});
	},

	get_items(frm) {
		frm.clear_table("prod_plan_references");

		frappe.call({
			method: "get_items",
			freeze: true,
			doc: frm.doc,
			callback: function () {
				refresh_field("po_items");
			},
		});
	},
	combine_items(frm) {
		frm.clear_table("prod_plan_references");

		frappe.call({
			method: "combine_so_items",
			freeze: true,
			doc: frm.doc,
			callback: function () {
				frm.refresh_field("po_items");
				if (frm.doc.sub_assembly_items.length > 0) {
					frm.trigger("get_sub_assembly_items");
				}
			},
		});
	},

	combine_sub_items(frm) {
		if (frm.doc.sub_assembly_items.length > 0) {
			frm.clear_table("sub_assembly_items");
			frm.trigger("get_sub_assembly_items");
		}
	},

	get_sub_assembly_items(frm) {
		frm.dirty();

		frappe.call({
			method: "get_sub_assembly_items",
			freeze: true,
			doc: frm.doc,
			callback: function () {
				refresh_field("sub_assembly_items");
			},
		});
	},

	toggle_for_warehouse(frm) {
		frm.toggle_reqd("for_warehouse", true);
	},

	toggle_mrp_scope_fields(frm) {
		const show_manual_scope = frm.doc.mrp_warehouse_scope === "Selected Warehouses";
		frm.toggle_display("warehouses", show_manual_scope);
		frm.toggle_reqd("warehouses", show_manual_scope);
	},

	get_items_for_mr(frm) {
		if (!frm.doc.for_warehouse) {
			frm.trigger("toggle_for_warehouse");
			frappe.throw(__("Select the Warehouse"));
		}

		frm.events.get_items_for_material_requests(frm, [
			{
				warehouse: frm.doc.for_warehouse,
			},
		]);
	},

	transfer_materials(frm) {
		if (!frm.doc.for_warehouse) {
			frm.trigger("toggle_for_warehouse");
			frappe.throw(__("Select the Warehouse"));
		}

		if (frm.doc.mrp_warehouse_scope === "Selected Warehouses" && !frm.doc.warehouses?.length) {
			frappe.throw(__("Please select at least one MRP Scope Warehouse."));
		}

		frm.set_value("consider_minimum_order_qty", 0);
		frm.events.get_items_for_material_requests(frm);
	},

	mrp_warehouse_scope(frm) {
		frm.trigger("toggle_mrp_scope_fields");
	},

	get_items_for_material_requests(frm, warehouses) {
		frappe.call({
			method: "erpnext.manufacturing.doctype.production_plan.production_plan.get_items_for_material_requests",
			freeze: true,
			args: {
				doc: frm.doc,
				warehouses: warehouses || [],
			},
			callback: function (r) {
				if (r.message) {
					frm.set_value("mr_items", []);
					r.message.forEach((row) => {
						let d = frm.add_child("mr_items");
						for (let field in row) {
							if (field !== "name") {
								d[field] = row[field];
							}
						}
					});
				}
				refresh_field("mr_items");
			},
		});
	},

	download_materials_required(frm) {
		const warehouses_data = [];

		if (frm.doc.for_warehouse) {
			warehouses_data.push({ warehouse: frm.doc.for_warehouse });
		}

		const fields = [
			{
				fieldname: "warehouses",
				fieldtype: "Table MultiSelect",
				label: __("Warehouses"),
				default: warehouses_data,
				options: "Production Plan Material Request Warehouse",
				reqd: 1,
				get_query: function () {
					return {
						filters: {
							company: frm.doc.company,
						},
					};
				},
			},
		];

		frappe.prompt(
			fields,
			(row) => {
				let get_template_url =
					"erpnext.manufacturing.doctype.production_plan.production_plan.download_raw_materials";
				open_url_post(frappe.request.url, {
					cmd: get_template_url,
					doc: frm.doc,
					warehouses: row.warehouses,
				});
			},
			__("Select Warehouses to get Stock for Materials Planning"),
			__("Get Stock")
		);
	},

	show_progress(frm) {
		var bars = [];
		var message = "";
		var title = "";

		// produced qty
		let item_wise_qty = {};
		frm.doc.po_items.forEach((data) => {
			if (!item_wise_qty[data.item_code]) {
				item_wise_qty[data.item_code] = data.produced_qty;
			} else {
				item_wise_qty[data.item_code] += data.produced_qty;
			}
		});

		if (item_wise_qty) {
			for (var key in item_wise_qty) {
				title += __("Item {0}: {1} qty produced. ", [key, item_wise_qty[key]]);
			}
		}

		bars.push({
			title: title,
			width: (frm.doc.total_produced_qty / frm.doc.total_planned_qty) * 100 + "%",
			progress_class: "progress-bar-success",
		});
		if (bars[0].width == "0%") {
			bars[0].width = "0.5%";
		}
		message = title;
		frm.dashboard.add_progress(__("Status"), bars, message);
	},
});

frappe.ui.form.on("Production Plan Item", {
	item_code(frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		if (row.item_code) {
			frappe.call({
				method: "erpnext.manufacturing.doctype.production_plan.production_plan.get_item_data",
				args: {
					item_code: row.item_code,
				},
				callback: function (r) {
					for (let key in r.message) {
						frappe.model.set_value(cdt, cdn, key, r.message[key]);
					}
				},
			});
		}
	},
});

frappe.ui.form.on("Material Request Plan Item", {
	warehouse(frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		if (row.warehouse && row.item_code && frm.doc.company) {
			frappe.call({
				method: "erpnext.manufacturing.doctype.production_plan.production_plan.get_bin_details",
				args: {
					row: row,
					company: frm.doc.company,
					for_warehouse: row.warehouse,
				},
				callback: function (r) {
					if (r.message) {
						let { projected_qty, actual_qty } = r.message[0];

						frappe.model.set_value(cdt, cdn, {
							projected_qty: projected_qty,
							actual_qty: actual_qty,
						});
					}
				},
			});
		}
	},

	material_request_type(frm, cdt, cdn) {
		let row = locals[cdt][cdn];

		if (row.from_warehouse && row.material_request_type !== "Material Transfer") {
			frappe.model.set_value(cdt, cdn, "from_warehouse", "");
		}
	},
});

frappe.ui.form.on("Production Plan Sales Order", {
	sales_order(frm, cdt, cdn) {
		let row = locals[cdt][cdn];
		const sales_order = row.sales_order;
		if (!sales_order) {
			return;
		}

		if (row.sales_order) {
			frm.call({
				method: "validate_sales_orders",
				doc: frm.doc,
				args: {
					sales_order: row.sales_order,
				},
				callback(r) {
					frappe.call({
						method: "erpnext.manufacturing.doctype.production_plan.production_plan.get_so_details",
						args: { sales_order },
						callback(r) {
							const { transaction_date, customer, grand_total } = r.message;
							frappe.model.set_value(cdt, cdn, "sales_order_date", transaction_date);
							frappe.model.set_value(cdt, cdn, "customer", customer);
							frappe.model.set_value(cdt, cdn, "grand_total", grand_total);
						},
					});
				},
			});
		}
	},
});

frappe.ui.form.on("Production Plan Sub Assembly Item", {
	fg_warehouse(frm, cdt, cdn) {
		erpnext.utils.copy_value_in_all_rows(frm.doc, cdt, cdn, "sub_assembly_items", "fg_warehouse");

		let row = locals[cdt][cdn];
		if (row.fg_warehouse && row.production_item) {
			let child_row = {
				item_code: row.production_item,
				warehouse: row.fg_warehouse,
			};

			frappe.call({
				method: "erpnext.manufacturing.doctype.production_plan.production_plan.get_bin_details",
				args: {
					row: child_row,
					company: frm.doc.company,
					for_warehouse: row.fg_warehouse,
				},
				callback: function (r) {
					if (r.message && r.message.length) {
						frappe.model.set_value(cdt, cdn, "actual_qty", r.message[0].actual_qty);
					}
				},
			});
		}
	},
});

frappe.tour["Production Plan"] = [
	{
		fieldname: "get_items_from",
		title: "Get Items From",
		description: __(
			"Select whether to get items from a Sales Order or a Material Request. For now select <b>Sales Order</b>.\n A Production Plan can also be created manually where you can select the Items to manufacture."
		),
	},
	{
		fieldname: "get_sales_orders",
		title: "Get Sales Orders",
		description: __("Click on Get Sales Orders to fetch sales orders based on the above filters."),
	},
	{
		fieldname: "get_items",
		title: "Get Finished Goods for Manufacture",
		description: __(
			"Click on 'Get Finished Goods for Manufacture' to fetch the items from the above Sales Orders. Items only for which a BOM is present will be fetched."
		),
	},
	{
		fieldname: "po_items",
		title: "Finished Goods",
		description: __(
			"On expanding a row in the Items to Manufacture table, you'll see an option to 'Include Exploded Items'. Ticking this includes raw materials of the sub-assembly items in the production process."
		),
	},
	{
		fieldname: "include_non_stock_items",
		title: "Include Non Stock Items",
		description: __(
			"To include non-stock items in the material request planning. i.e. Items for which 'Maintain Stock' checkbox is unticked."
		),
	},
	{
		fieldname: "include_subcontracted_items",
		title: "Include Subcontracted Items",
		description: __("To add subcontracted Item's raw materials if include exploded items is disabled."),
	},
];
