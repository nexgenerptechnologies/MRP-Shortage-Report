import datetime
import frappe
from frappe import _
from frappe.utils import add_days, cint, escape_html, flt, getdate, today


AMEND_KEY_PREFIX = "ads_amend_"


def execute(filters=None):
	filters = frappe._dict(filters or {})
	start_date = getdate(filters.get("from_date") or today())
	end_date = getdate(filters.get("to_date") or add_days(start_date, 30))

	if end_date < start_date:
		frappe.throw(_("To Date cannot be before From Date"))

	schedule_view = filters.get("schedule_view") or "Daily (Each Day of Month)"
	default_shift_hours = flt(filters.get("default_shift_hours")) or 8.0
	efficiency_pct = flt(filters.get("efficiency_pct")) or 100.0
	if efficiency_pct <= 0:
		efficiency_pct = 100.0

	buckets, working_days_count = build_date_buckets(start_date, end_date, schedule_view)
	columns = get_columns(buckets)
	data, report_summary, message = get_data(
		filters, start_date, end_date, buckets, working_days_count, default_shift_hours, efficiency_pct
	)
	return columns, data, message, None, report_summary


def build_date_buckets(start_date, end_date, schedule_view):
	"""Build non-Sunday daily or weekly date buckets between start_date and end_date."""
	working_days = []
	cur = start_date
	while cur <= end_date:
		if cur.weekday() != 6:  # Exclude Sunday
			working_days.append(cur)
		cur = add_days(cur, 1)

	if schedule_view == "Weekly":
		weeks = []
		current_week = None
		for d in working_days:
			iso_year, iso_week, _ = d.isocalendar()
			week_id = (iso_year, iso_week)
			if not current_week or current_week["week_id"] != week_id:
				current_week = {
					"week_id": week_id,
					"dates": [],
				}
				weeks.append(current_week)
			current_week["dates"].append(d)

		buckets = []
		for idx, w in enumerate(weeks, start=1):
			first_d = w["dates"][0]
			last_d = w["dates"][-1]
			label = f"W{idx} ({first_d.strftime('%d.%m')}-{last_d.strftime('%d.%m')})"
			buckets.append({
				"fieldname": f"w_{w['week_id'][0]}_{w['week_id'][1]}",
				"label": label,
				"dates": set(w["dates"]),
			})
		return buckets, len(working_days)

	buckets = [
		{
			"fieldname": f"d_{d.strftime('%Y_%m_%d')}",
			"label": d.strftime("%d.%m.%Y"),
			"dates": {d},
		}
		for d in working_days
	]
	return buckets, len(working_days)


def get_columns(buckets):
	columns = [
		{"fieldname": "sl_no", "label": _("SL No."), "fieldtype": "Int", "width": 65},
		{"fieldname": "sales_order", "label": _("Sales Order"), "fieldtype": "Link", "options": "Sales Order", "width": 140},
		{"fieldname": "customer", "label": _("Customer"), "fieldtype": "Link", "options": "Customer", "width": 150},
		{"fieldname": "item_code", "label": _("Item Code"), "fieldtype": "Link", "options": "Item", "width": 130},
		{"fieldname": "item_name", "label": _("Item Name"), "fieldtype": "Data", "width": 180},
		{"fieldname": "po_no", "label": _("PO No."), "fieldtype": "Data", "width": 130},
		{"fieldname": "po_date", "label": _("PO Date"), "fieldtype": "Date", "width": 100},
		{"fieldname": "po_rec_date", "label": _("PO Rec. Date"), "fieldtype": "Date", "width": 105},
		{"fieldname": "po_qty", "label": _("PO Qty"), "fieldtype": "Float", "width": 100},
		{"fieldname": "pending_qty", "label": _("Pending Qty"), "fieldtype": "Float", "width": 110},
		{"fieldname": "bottleneck_machine", "label": _("Bottleneck Machine"), "fieldtype": "Data", "width": 155},
		{"fieldname": "daily_capacity", "label": _("Daily Capacity"), "fieldtype": "Float", "width": 115},
		{"fieldname": "cycle_time_mins", "label": _("Cycle Time (mins)"), "fieldtype": "Float", "precision": 4, "width": 125},
		{"fieldname": "hrs_required", "label": _("Hrs Required"), "fieldtype": "Float", "precision": 2, "width": 110},
		{"fieldname": "machine_load_pct", "label": _("Machine Load %"), "fieldtype": "Percent", "precision": 1, "width": 125},
	]

	for b in buckets:
		columns.append({
			"fieldname": b["fieldname"],
			"label": b["label"],
			"fieldtype": "Data",
			"width": 105,
		})

	columns.extend([
		{"fieldname": "final_delivery_date", "label": _("Final Expected Delivery Date"), "fieldtype": "Date", "width": 165},
		{"fieldname": "amend_action", "label": _("Amend Date"), "fieldtype": "Data", "width": 95},
		{"fieldname": "auto_delivery_date", "label": _("Auto Delivery Date"), "fieldtype": "Date", "hidden": 1},
		{"fieldname": "so_item_name", "label": _("SO Item"), "fieldtype": "Data", "hidden": 1},
		{"fieldname": "is_amended", "label": _("Is Amended"), "fieldtype": "Check", "hidden": 1},
	])
	return columns


def parse_multi(val):
	if not val:
		return []
	if isinstance(val, str):
		return [v.strip() for v in val.split(",") if v.strip()]
	return list(val)


def get_sales_order_items(filters, start_date):
	conditions = ["so.docstatus = 1", "so.status NOT IN ('Closed', 'Cancelled')"]
	values = {}

	f_so = parse_multi(filters.get("sales_order"))
	f_cust = parse_multi(filters.get("customer"))
	f_item = parse_multi(filters.get("item_code"))
	show_completed = cint(filters.get("show_completed", 1))

	if f_so:
		conditions.append("so.name IN %(sales_order)s")
		values["sales_order"] = tuple(f_so)
	if f_cust:
		conditions.append("so.customer IN %(customer)s")
		values["customer"] = tuple(f_cust)
	if f_item:
		conditions.append("soi.item_code IN %(item_code)s")
		values["item_code"] = tuple(f_item)

	if not show_completed:
		conditions.append("(soi.qty - IFNULL(soi.delivered_qty, 0)) > 0")
	elif not f_so:
		values["completed_cutoff"] = add_days(start_date, -90)
		conditions.append(
			"((soi.qty - IFNULL(soi.delivered_qty, 0)) > 0 OR so.transaction_date >= %(completed_cutoff)s)"
		)

	sql = f"""
		SELECT
			soi.name AS so_item_name,
			so.name AS sales_order,
			so.customer,
			so.po_no,
			so.po_date,
			so.transaction_date AS po_rec_date,
			soi.item_code,
			soi.item_name,
			soi.qty AS po_qty,
			GREATEST(soi.qty - IFNULL(soi.delivered_qty, 0), 0) AS pending_qty,
			soi.bom_no AS soi_bom_no,
			soi.idx
		FROM `tabSales Order Item` soi
		INNER JOIN `tabSales Order` so ON soi.parent = so.name
		WHERE {" AND ".join(conditions)}
		ORDER BY
			COALESCE(so.po_date, so.transaction_date) ASC,
			so.transaction_date ASC,
			so.name ASC,
			soi.idx ASC
	"""
	return frappe.db.sql(sql, values, as_dict=True)


def get_workstation_pool_maps(default_shift_hours, efficiency_pct):
	"""Sum active Workstation capacity per Workstation and per Workstation Type."""
	default_raw_mins = default_shift_hours * 60.0
	eff_factor = efficiency_pct / 100.0

	ws_rows = frappe.db.sql(
		"""
		SELECT name, workstation_type, IFNULL(production_capacity, 1) AS production_capacity
		FROM `tabWorkstation`
		WHERE IFNULL(status, '') != 'Off'
		""",
		as_dict=True,
	)

	wh_rows = frappe.db.sql(
		"""
		SELECT parent, start_time, end_time
		FROM `tabWorkstation Working Hour`
		WHERE enabled = 1
		""",
		as_dict=True,
	)

	hours_by_ws = {}
	for r in wh_rows:
		mins = _diff_minutes(r.start_time, r.end_time)
		if mins > 0:
			hours_by_ws[r.parent] = hours_by_ws.get(r.parent, 0.0) + mins

	ws_map = {}
	ws_type_map = {}

	for ws in ws_rows:
		base_mins = hours_by_ws.get(ws.name, 0.0) or default_raw_mins
		cap = flt(ws.production_capacity) or 1.0
		effective_mins = base_mins * cap * eff_factor

		ws_map[ws.name] = {
			"mins": effective_mins,
			"machine_count": cap,
			"label": ws.name,
		}

		if ws.workstation_type:
			if ws.workstation_type not in ws_type_map:
				ws_type_map[ws.workstation_type] = {
					"mins": 0.0,
					"machine_count": 0.0,
					"label": ws.workstation_type,
				}
			ws_type_map[ws.workstation_type]["mins"] += effective_mins
			ws_type_map[ws.workstation_type]["machine_count"] += cap

	return ws_map, ws_type_map, default_raw_mins * eff_factor


def _diff_minutes(start_time, end_time):
	if start_time is None or end_time is None:
		return 0.0
	start_sec = _to_seconds(start_time)
	end_sec = _to_seconds(end_time)
	if end_sec <= start_sec:
		end_sec += 86400
	return (end_sec - start_sec) / 60.0


def _to_seconds(val):
	if isinstance(val, datetime.timedelta):
		return val.total_seconds()
	if isinstance(val, datetime.time):
		return val.hour * 3600 + val.minute * 60 + val.second
	parts = str(val).split(":")
	h = int(parts[0]) if len(parts) > 0 else 0
	m = int(parts[1]) if len(parts) > 1 else 0
	s = float(parts[2]) if len(parts) > 2 else 0.0
	return h * 3600 + m * 60 + s


def get_item_bottleneck_info_map(so_items, default_shift_hours, efficiency_pct):
	"""Return bottleneck machine pool, cycle time (mins/unit), and daily capacity per SO item."""
	item_codes = list({row.item_code for row in so_items if row.item_code})
	if not item_codes:
		return {}

	ws_map, ws_type_map, default_eff_mins = get_workstation_pool_maps(default_shift_hours, efficiency_pct)

	bom_rows = frappe.db.sql(
		"""
		SELECT name, item, IFNULL(quantity, 1) AS quantity, is_default
		FROM `tabBOM`
		WHERE docstatus = 1 AND is_active = 1 AND item IN %(items)s
		ORDER BY is_default DESC, modified DESC
		""",
		{"items": tuple(item_codes)},
		as_dict=True,
	)

	default_bom_by_item = {}
	bom_qty_map = {}
	for b in bom_rows:
		bom_qty_map[b.name] = flt(b.quantity) or 1.0
		if b.item not in default_bom_by_item:
			default_bom_by_item[b.item] = b.name

	bom_names = set(default_bom_by_item.values())
	for row in so_items:
		if row.soi_bom_no:
			bom_names.add(row.soi_bom_no)

	if not bom_names:
		return {}

	missing_boms = [b for b in bom_names if b not in bom_qty_map]
	if missing_boms:
		extra_boms = frappe.db.sql(
			"SELECT name, IFNULL(quantity, 1) AS quantity FROM `tabBOM` WHERE name IN %(boms)s",
			{"boms": tuple(missing_boms)},
			as_dict=True,
		)
		for b in extra_boms:
			bom_qty_map[b.name] = flt(b.quantity) or 1.0

	ops = frappe.db.sql(
		"""
		SELECT parent, operation, workstation, workstation_type, IFNULL(time_in_mins, 0) AS time_in_mins
		FROM `tabBOM Operation`
		WHERE parent IN %(boms)s
		""",
		{"boms": tuple(bom_names)},
		as_dict=True,
	)

	ops_by_bom = {}
	for op in ops:
		ops_by_bom.setdefault(op.parent, []).append(op)

	def calc_bom_bottleneck(bom_no, item_code):
		if not bom_no or bom_no not in ops_by_bom:
			return None
		bom_qty = bom_qty_map.get(bom_no, 1.0)
		best = None

		for op in ops_by_bom[bom_no]:
			if flt(op.time_in_mins) <= 0:
				continue
			time_per_unit = flt(op.time_in_mins) / bom_qty

			if op.workstation_type:
				pool_key = ("type", op.workstation_type)
				ws_info = ws_type_map.get(
					op.workstation_type,
					{"mins": default_eff_mins, "machine_count": 1.0, "label": op.workstation_type},
				)
			elif op.workstation:
				pool_key = ("ws", op.workstation)
				ws_info = ws_map.get(
					op.workstation,
					{"mins": default_eff_mins, "machine_count": 1.0, "label": op.workstation},
				)
			else:
				pool_key = ("item", item_code)
				ws_info = {
					"mins": default_eff_mins,
					"machine_count": 1.0,
					"label": op.operation or "Default Shift",
				}

			daily_cap = ws_info["mins"] / time_per_unit
			if best is None or daily_cap < best["daily_capacity"]:
				best = {
					"pool_key": pool_key,
					"pool_label": ws_info["label"],
					"machine_count": ws_info["machine_count"],
					"pool_daily_mins": ws_info["mins"],
					"cycle_time_mins": time_per_unit,
					"daily_capacity": round(daily_cap, 2),
				}
		return best

	bom_cache = {}
	info_map = {}
	for row in so_items:
		bom_no = row.soi_bom_no or default_bom_by_item.get(row.item_code)
		cache_key = (bom_no, row.item_code)
		if cache_key not in bom_cache:
			bom_cache[cache_key] = calc_bom_bottleneck(bom_no, row.item_code)
		info_map[row.so_item_name] = bom_cache[cache_key]
	return info_map


def get_amended_dates_map(so_item_names):
	if not so_item_names:
		return {}
	keys = [f"{AMEND_KEY_PREFIX}{name}" for name in so_item_names]
	rows = frappe.db.sql(
		"""
		SELECT defkey, defvalue
		FROM `tabDefaultValue`
		WHERE parent = '__default' AND defkey IN %(keys)s
		""",
		{"keys": tuple(keys)},
		as_dict=True,
	)
	prefix_len = len(AMEND_KEY_PREFIX)
	return {r.defkey[prefix_len:]: r.defvalue for r in rows if r.defvalue}


def next_working_day(d):
	d = add_days(d, 1)
	while d.weekday() == 6:
		d = add_days(d, 1)
	return d


def current_or_next_working_day(d):
	while d.weekday() == 6:
		d = add_days(d, 1)
	return d


def format_qty(qty):
	if abs(qty - round(qty)) < 1e-6:
		return f"{int(round(qty)):,}"
	return f"{qty:,.2f}"


def format_machine_label(info):
	if not info:
		return _("No BOM")
	cnt = info["machine_count"]
	cnt_str = int(cnt) if abs(cnt - round(cnt)) < 1e-6 else round(cnt, 1)
	return f"{info['pool_label']} ({cnt_str}x)"


def get_data(filters, start_date, end_date, buckets, working_days_count, default_shift_hours, efficiency_pct):
	so_items = get_sales_order_items(filters, start_date)
	if not so_items:
		return [], [], None

	info_map = get_item_bottleneck_info_map(so_items, default_shift_hours, efficiency_pct)
	amended_map = get_amended_dates_map([r.so_item_name for r in so_items])

	# Group SO items by bottleneck machine pool for Finite Machine Loading (FIFO)
	pool_groups = {}
	pool_meta = {}
	for row in so_items:
		info = info_map.get(row.so_item_name)
		if not info:
			continue
		pk = info["pool_key"]
		pool_groups.setdefault(pk, []).append(row)
		if pk not in pool_meta:
			pool_meta[pk] = {
				"label": info["pool_label"],
				"machine_count": info["machine_count"],
				"pool_daily_mins": info["pool_daily_mins"],
				"total_req_hrs": 0.0,
				"orders": [],
			}
		pending = flt(row.pending_qty)
		cycle_mins = flt(info["cycle_time_mins"])
		req_hrs = (pending * cycle_mins) / 60.0 if pending > 0 and cycle_mins > 0 else 0.0
		pool_meta[pk]["total_req_hrs"] += req_hrs
		if req_hrs > 0:
			pool_meta[pk]["orders"].append({
				"sales_order": row.sales_order,
				"item_name": row.item_name or row.item_code,
				"pending_qty": pending,
				"cycle_time_mins": cycle_mins,
				"req_hrs": req_hrs,
			})

	max_sim_date = add_days(start_date, 730)
	allocations = {}
	auto_dates = {}

	for pk, rows in pool_groups.items():
		pool_daily_mins = pool_meta[pk]["pool_daily_mins"]
		cursor_date = current_or_next_working_day(start_date)
		remaining_day_mins = pool_daily_mins

		for row in rows:
			pending = flt(row.pending_qty)
			info = info_map.get(row.so_item_name)
			cycle_mins = flt(info["cycle_time_mins"]) if info else 0.0
			allocations[row.so_item_name] = {}

			if pending <= 0 or cycle_mins <= 0 or pool_daily_mins <= 0:
				auto_dates[row.so_item_name] = None
				continue

			mins_needed = pending * cycle_mins

			while mins_needed > 1e-6 and cursor_date <= max_sim_date:
				if remaining_day_mins <= 1e-6:
					cursor_date = next_working_day(cursor_date)
					remaining_day_mins = pool_daily_mins
					continue

				take_mins = min(mins_needed, remaining_day_mins)
				take_qty = take_mins / cycle_mins
				if start_date <= cursor_date <= end_date:
					allocations[row.so_item_name][cursor_date] = (
						allocations[row.so_item_name].get(cursor_date, 0.0) + take_qty
					)
				mins_needed -= take_mins
				remaining_day_mins -= take_mins

				if mins_needed <= 1e-6:
					auto_dates[row.so_item_name] = cursor_date
					break

				cursor_date = next_working_day(cursor_date)
				remaining_day_mins = pool_daily_mins

			if mins_needed > 1e-6:
				auto_dates[row.so_item_name] = None

	# Calculate Load % per machine pool for the selected date window
	pool_load_pct = {}
	report_summary = []
	breakdown_rows = []
	eff_factor = efficiency_pct / 100.0

	for pk, meta in sorted(
		pool_meta.items(),
		key=lambda kv: (kv[1]["total_req_hrs"] / max((kv[1]["pool_daily_mins"] / 60.0) * max(working_days_count, 1), 1e-6)),
		reverse=True,
	):
		avail_hrs = (meta["pool_daily_mins"] / 60.0) * working_days_count
		req_hrs = meta["total_req_hrs"]
		load_pct = round((req_hrs / avail_hrs) * 100.0, 1) if avail_hrs > 0 else 0.0
		pool_load_pct[pk] = load_pct

		if req_hrs > 0:
			cnt = meta["machine_count"]
			cnt_str = int(cnt) if abs(cnt - round(cnt)) < 1e-6 else round(cnt, 1)
			indicator = "Red" if load_pct > 100 else ("Orange" if load_pct > 85 else "Green")
			report_summary.append({
				"label": f"{meta['label']} ({cnt_str}x)",
				"value": f"{load_pct}%",
				"indicator": indicator,
				"datatype": "Data",
			})
			shift_hrs_per_machine = (
				(meta["pool_daily_mins"] / (cnt * 60.0 * eff_factor))
				if cnt > 0 and eff_factor > 0
				else default_shift_hours
			)
			breakdown_rows.append({
				"label": meta["label"],
				"cnt_str": cnt_str,
				"shift_hrs": shift_hrs_per_machine,
				"working_days": working_days_count,
				"efficiency_pct": efficiency_pct,
				"avail_hrs": avail_hrs,
				"req_hrs": req_hrs,
				"load_pct": load_pct,
				"orders": meta["orders"],
			})

	message = build_breakdown_message(breakdown_rows)

	result = []
	for idx, row in enumerate(so_items, start=1):
		pending = flt(row.pending_qty)
		info = info_map.get(row.so_item_name)
		daily_cap = flt(info["daily_capacity"]) if info else 0.0
		cycle_mins = round(flt(info["cycle_time_mins"]), 4) if info else 0.0
		hrs_req = round((pending * flt(info["cycle_time_mins"])) / 60.0, 2) if info and pending > 0 else 0.0
		load_pct = pool_load_pct.get(info["pool_key"], 0.0) if info else 0.0

		item_alloc = allocations.get(row.so_item_name, {})
		auto_date = auto_dates.get(row.so_item_name)
		amended_date = amended_map.get(row.so_item_name)
		final_date = amended_date or (auto_date.strftime("%Y-%m-%d") if auto_date else None)

		out = frappe._dict({
			"sl_no": idx,
			"sales_order": row.sales_order,
			"customer": row.customer,
			"item_code": row.item_code,
			"item_name": row.item_name,
			"po_no": row.po_no,
			"po_date": row.po_date,
			"po_rec_date": row.po_rec_date,
			"po_qty": row.po_qty,
			"pending_qty": pending,
			"bottleneck_machine": format_machine_label(info),
			"daily_capacity": daily_cap,
			"cycle_time_mins": cycle_mins,
			"hrs_required": hrs_req,
			"machine_load_pct": load_pct,
			"final_delivery_date": final_date,
			"auto_delivery_date": auto_date.strftime("%Y-%m-%d") if auto_date else "",
			"so_item_name": row.so_item_name,
			"is_amended": 1 if amended_date else 0,
		})

		cum_scheduled = 0.0
		for b in buckets:
			if pending <= 0:
				out[b["fieldname"]] = "Complete"
				continue

			bucket_qty = sum(item_alloc.get(d, 0.0) for d in b["dates"])
			if cum_scheduled >= pending - 1e-6:
				out[b["fieldname"]] = "Complete"
			elif bucket_qty > 0:
				out[b["fieldname"]] = format_qty(bucket_qty)
				cum_scheduled += bucket_qty
			else:
				out[b["fieldname"]] = 0

		result.append(out)

	return result, report_summary, message


def build_breakdown_message(breakdown_rows):
	if not breakdown_rows:
		return None

	trs = []
	for b in breakdown_rows:
		color = "#c62828" if b["load_pct"] > 100 else ("#ef6c00" if b["load_pct"] > 85 else "#2e7d32")
		order_lines = []
		for o in b["orders"]:
			order_lines.append(
				f"<tr>"
				f"<td style='padding:3px 6px;'>{escape_html(o['sales_order'])}</td>"
				f"<td style='padding:3px 6px;'>{escape_html(o['item_name'])}</td>"
				f"<td style='padding:3px 6px; text-align:right;'>{format_qty(o['pending_qty'])}</td>"
				f"<td style='padding:3px 6px; text-align:right;'>{o['cycle_time_mins']:.4f}m</td>"
				f"<td style='padding:3px 6px; text-align:right; font-weight:600;'>{o['req_hrs']:.2f} hrs</td>"
				f"</tr>"
			)

		orders_table = (
			"<details style='margin-top:4px;'>"
			f"<summary style='cursor:pointer; color:#1565c0; font-size:12px;'>"
			f"<b>{b['req_hrs']:,.1f} hrs</b> ({len(b['orders'])} orders — click to inspect)</summary>"
			"<table class='table table-bordered' style='margin-top:6px; font-size:11px; background:#fff;'>"
			"<thead><tr>"
			"<th>Sales Order</th><th>Item</th><th style='text-align:right;'>Pending Qty</th>"
			"<th style='text-align:right;'>Cycle Time</th><th style='text-align:right;'>Hrs (Qty × Time ÷ 60)</th>"
			"</tr></thead>"
			f"<tbody>{''.join(order_lines)}</tbody>"
			"</table></details>"
		)

		avail_formula = (
			f"{b['cnt_str']}x × {b['shift_hrs']:.1f}h × {b['working_days']}d × {b['efficiency_pct']:g}% "
			f"= <b>{b['avail_hrs']:,.1f} hrs</b>"
		)

		trs.append(
			"<tr>"
			f"<td style='padding:6px 8px; font-weight:600;'>{escape_html(b['label'])} ({b['cnt_str']}x)</td>"
			f"<td style='padding:6px 8px;'>{orders_table}</td>"
			f"<td style='padding:6px 8px;'>{avail_formula}</td>"
			f"<td style='padding:6px 8px; text-align:right; font-weight:700; color:{color};'>{b['load_pct']:.1f}%</td>"
			"</tr>"
		)

	return (
		"<details style='margin:6px 0 10px 0; padding:8px 12px; background:#f8f9fa; border:1px solid #e2e8f0; border-radius:6px;'>"
		"<summary style='cursor:pointer; font-weight:600; color:#334155;'>"
		"Machine Hours Calculation Breakdown (Click to expand)"
		"</summary>"
		"<div style='overflow-x:auto; margin-top:8px;'>"
		"<table class='table table-bordered' style='margin-bottom:0; font-size:12px; background:#fff;'>"
		"<thead><tr>"
		"<th>Machine / Type</th>"
		"<th>Required Hrs (Sum of Pending Orders)</th>"
		"<th>Available Hrs (Machines × Shift × Working Days × Eff %)</th>"
		"<th style='text-align:right;'>Load %</th>"
		"</tr></thead>"
		f"<tbody>{''.join(trs)}</tbody>"
		"</table></div></details>"
	)


@frappe.whitelist()
def amend_delivery_date(so_item_name, delivery_date=""):
	if not frappe.has_permission("Sales Order", "write"):
		frappe.throw(_("Not permitted to amend Sales Order delivery dates"), frappe.PermissionError)

	if not so_item_name or not frappe.db.exists("Sales Order Item", so_item_name):
		frappe.throw(_("Invalid Sales Order Item"))

	key = f"{AMEND_KEY_PREFIX}{so_item_name}"
	if delivery_date:
		parsed_date = getdate(delivery_date).strftime("%Y-%m-%d")
		frappe.db.set_default(key, parsed_date)
		frappe.db.set_value("Sales Order Item", so_item_name, "delivery_date", parsed_date)
	else:
		frappe.db.sql(
			"DELETE FROM `tabDefaultValue` WHERE parent = '__default' AND defkey = %s",
			(key,),
		)

	return {"status": "ok"}
