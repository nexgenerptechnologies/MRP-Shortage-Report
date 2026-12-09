import frappe
from frappe import _
from frappe.utils import cint, flt, get_last_day, getdate, today


def execute(filters=None):
	filters = frappe._dict(filters or {})
	columns = get_columns()
	data = get_data(filters)
	return columns, data


def get_columns():
	return [
		{"fieldname": "item_code", "label": _("Item Code"), "fieldtype": "Link", "options": "Item", "width": 150},
		{"fieldname": "item_name", "label": _("Item Name"), "fieldtype": "Data", "width": 180},
		{"fieldname": "customer_name", "label": _("Customer Name"), "fieldtype": "Data", "width": 170},
		{"fieldname": "pending_so_qty", "label": _("Pending SO Qty"), "fieldtype": "Float", "precision": 2, "width": 130},
		{"fieldname": "stock", "label": _("Stock"), "fieldtype": "Float", "precision": 2, "width": 110},
		{"fieldname": "sfg_stock", "label": _("SFG Stock"), "fieldtype": "Float", "precision": 2, "width": 115},
		{"fieldname": "qty_at_subcon", "label": _("Qty at Subcon."), "fieldtype": "Float", "precision": 2, "width": 130},
		{"fieldname": "total_stock", "label": _("Total Stock"), "fieldtype": "Float", "precision": 2, "width": 120},
		{"fieldname": "net_required", "label": _("Net Required"), "fieldtype": "Float", "precision": 2, "width": 125},
		{"fieldname": "asking_rate", "label": _("Asking Rate"), "fieldtype": "Float", "precision": 2, "width": 120},
		{"fieldname": "pct_stock", "label": _("% Stock"), "fieldtype": "Percent", "precision": 1, "width": 100},
	]


def parse_multi(val):
	if not val:
		return []
	if isinstance(val, str):
		return [v.strip() for v in val.split(",") if v.strip()]
	return list(val)


def get_pending_so_items(filters):
	conditions = [
		"so.docstatus = 1",
		"so.status NOT IN ('Closed', 'Cancelled', 'Completed')",
		"(soi.qty - IFNULL(soi.delivered_qty, 0)) > 0",
	]
	values = {}

	if filters.get("company"):
		conditions.append("so.company = %(company)s")
		values["company"] = filters.get("company")
	if filters.get("from_date"):
		conditions.append("so.transaction_date >= %(from_date)s")
		values["from_date"] = filters.get("from_date")
	if filters.get("to_date"):
		conditions.append("so.transaction_date <= %(to_date)s")
		values["to_date"] = filters.get("to_date")

	f_cust = parse_multi(filters.get("customer"))
	f_item = parse_multi(filters.get("item_code"))
	f_so = parse_multi(filters.get("sales_order"))

	if f_cust:
		conditions.append("so.customer IN %(customer)s")
		values["customer"] = tuple(f_cust)
	if f_item:
		conditions.append("soi.item_code IN %(item_code)s")
		values["item_code"] = tuple(f_item)
	if f_so:
		conditions.append("so.name IN %(sales_order)s")
		values["sales_order"] = tuple(f_so)

	sql = f"""
		SELECT
			soi.item_code,
			soi.item_name,
			so.customer,
			IFNULL(so.customer_name, so.customer) AS customer_name,
			(soi.qty - IFNULL(soi.delivered_qty, 0)) AS pending_qty
		FROM `tabSales Order Item` soi
		INNER JOIN `tabSales Order` so ON soi.parent = so.name
		WHERE {" AND ".join(conditions)}
	"""
	return frappe.db.sql(sql, values, as_dict=True)


def classify_warehouse(wh_row):
	w_type = (wh_row.warehouse_type or "").lower()
	parent_wh = (wh_row.parent_warehouse or "").lower()
	name = (wh_row.name or "").lower()

	if "subcontract" in w_type or "subcontract" in parent_wh or "subcontract" in name:
		return "subcon"

	sfg_keywords = ("work in progress", "wip", "semi-finished", "semi finished", "sfg")
	if any(k in w_type or k in parent_wh or k in name for k in sfg_keywords):
		return "sfg"

	return "fg"


def get_warehouse_stock_maps(company=None):
	"""Pre-fetch Bin stock grouped by (item_code, category: fg / sfg / subcon)."""
	wh_cond = "WHERE w.is_group = 0"
	values = {}
	if company:
		wh_cond += " AND w.company = %(company)s"
		values["company"] = company

	rows = frappe.db.sql(
		f"""
		SELECT
			b.item_code,
			w.name,
			w.warehouse_type,
			w.parent_warehouse,
			SUM(b.actual_qty) AS actual_qty
		FROM `tabBin` b
		INNER JOIN `tabWarehouse` w ON b.warehouse = w.name
		{wh_cond}
		GROUP BY b.item_code, w.name
		HAVING actual_qty != 0
		""",
		values,
		as_dict=True,
	)

	stock_map = {"fg": {}, "sfg": {}, "subcon": {}}
	for r in rows:
		cat = classify_warehouse(r)
		qty = flt(r.actual_qty)
		stock_map[cat][r.item_code] = stock_map[cat].get(r.item_code, 0.0) + qty
	return stock_map


def get_data(filters):
	so_rows = get_pending_so_items(filters)
	if not so_rows:
		return []

	stock_map = get_warehouse_stock_maps(filters.get("company"))

	bom_yield_cache = {}
	uom_cache = {}
	kgs_factor_cache = {}
	bom_items_cache = {}
	bom_qty_cache = {}
	default_bom_cache = {}

	def get_default_bom(item_code):
		if item_code not in default_bom_cache:
			default_bom_cache[item_code] = frappe.db.get_value("Item", item_code, "default_bom")
		return default_bom_cache[item_code]

	def get_bom_items(bom_no):
		if bom_no not in bom_items_cache:
			bom_items_cache[bom_no] = frappe.db.sql(
				"SELECT item_code, bom_no, stock_qty FROM `tabBOM Item` WHERE parent = %s",
				(bom_no,),
				as_dict=True,
			)
		return bom_items_cache[bom_no]

	def get_bom_qty(bom_no):
		if bom_no not in bom_qty_cache:
			bom_qty_cache[bom_no] = flt(frappe.db.get_value("BOM", bom_no, "quantity")) or 1.0
		return bom_qty_cache[bom_no]

	def get_stock_uom(item_code):
		if item_code not in uom_cache:
			item_doc = frappe.get_cached_doc("Item", item_code)
			uom_cache[item_code] = (item_doc.stock_uom or "").strip().lower()
		return uom_cache[item_code]

	def get_qty_per_fg_recursive(bom_no, target_item, current_qty=1.0, visited=None):
		if not bom_no:
			return 0.0
		if visited is None:
			visited = set()
		if bom_no in visited:
			return 0.0
		visited = visited | {bom_no}

		bom_base_qty = get_bom_qty(bom_no)
		total_found = 0.0
		for item in get_bom_items(bom_no):
			qty_per_parent = flt(item.stock_qty) / bom_base_qty
			required_qty = current_qty * qty_per_parent
			if item.item_code == target_item:
				total_found += required_qty
			if item.bom_no:
				total_found += get_qty_per_fg_recursive(item.bom_no, target_item, required_qty, visited)
		return total_found

	def get_yield_pcs(fg_item_code, component_item_code, component_qty):
		if fg_item_code == component_item_code:
			return component_qty
		fg_bom = get_default_bom(fg_item_code)
		if not fg_bom:
			return component_qty
		cache_key = (fg_bom, component_item_code)
		if cache_key not in bom_yield_cache:
			bom_yield_cache[cache_key] = get_qty_per_fg_recursive(fg_bom, component_item_code, 1.0)
		qty_per_fg = bom_yield_cache[cache_key]
		if qty_per_fg and qty_per_fg > 0:
			return component_qty / qty_per_fg
		return component_qty

	def get_kgs_factor(item_code):
		if item_code not in kgs_factor_cache:
			item_doc = frappe.get_cached_doc("Item", item_code)
			stock_uom = get_stock_uom(item_code)
			bom_no = item_doc.default_bom
			factor = 0.0
			if bom_no:
				bom_qty = get_bom_qty(bom_no)
				if stock_uom in ("kg", "kgs"):
					factor = bom_qty
				else:
					bom_items = frappe.db.sql("SELECT qty FROM `tabBOM Item` WHERE parent = %s", (bom_no,), as_dict=True)
					total_weight = sum(flt(bi.qty) for bi in bom_items)
					if total_weight > 0:
						factor = total_weight / bom_qty
			if not factor:
				factor = flt(getattr(item_doc, "weight_per_unit", 0.0))
			kgs_factor_cache[item_code] = factor
		return kgs_factor_cache[item_code]

	def get_qty_pcs(so_item_code, item_code, qty):
		if not qty:
			return 0.0
		if get_stock_uom(item_code) in ("kg", "kgs"):
			fg_qty = get_yield_pcs(so_item_code, item_code, qty)
		else:
			fg_qty = get_yield_pcs(so_item_code, item_code, qty) if so_item_code != item_code else qty

		if get_stock_uom(so_item_code) in ("kg", "kgs"):
			kgs_factor = get_kgs_factor(so_item_code)
			if kgs_factor > 0:
				return fg_qty / kgs_factor
		return fg_qty

	def get_bom_sfg_and_subcon_pcs(fg_item_code):
		sfg_total = 0.0
		subcon_total = 0.0
		seen_items = set()

		def walk(current_item, bom_no, visited_boms):
			nonlocal sfg_total, subcon_total
			if current_item not in seen_items:
				seen_items.add(current_item)
				raw_sfg = max(stock_map["sfg"].get(current_item, 0.0), 0.0)
				if raw_sfg > 0:
					sfg_total += get_qty_pcs(fg_item_code, current_item, raw_sfg)

				raw_subcon = max(stock_map["subcon"].get(current_item, 0.0), 0.0)
				if raw_subcon > 0:
					subcon_total += get_qty_pcs(fg_item_code, current_item, raw_subcon)

			if bom_no and bom_no not in visited_boms:
				next_visited = visited_boms | {bom_no}
				for child in get_bom_items(bom_no):
					if child.bom_no and not (child.item_code or "").startswith("FGD"):
						walk(child.item_code, child.bom_no, next_visited)

		walk(fg_item_code, get_default_bom(fg_item_code), set())
		return sfg_total, subcon_total

	# Aggregate cumulatively by (item_code, customer) in Pcs
	grouped = {}
	for r in so_rows:
		key = (r.item_code, r.customer)
		pending_pcs = get_qty_pcs(r.item_code, r.item_code, flt(r.pending_qty))
		if key not in grouped:
			grouped[key] = {
				"item_code": r.item_code,
				"item_name": r.item_name,
				"customer_name": r.customer_name,
				"pending_so_qty": 0.0,
			}
		grouped[key]["pending_so_qty"] += pending_pcs

	today_date = getdate(today())
	last_day = get_last_day(today_date)
	days_left = max((last_day - today_date).days, 1)

	item_stock_cache = {}
	only_shortage = cint(filters.get("only_shortage"))
	result = []

	for key, g in grouped.items():
		item_code = g["item_code"]
		if item_code not in item_stock_cache:
			raw_fg = max(stock_map["fg"].get(item_code, 0.0), 0.0)
			fg_pcs = get_qty_pcs(item_code, item_code, raw_fg)
			sfg_pcs, subcon_pcs = get_bom_sfg_and_subcon_pcs(item_code)
			item_stock_cache[item_code] = (fg_pcs, sfg_pcs, subcon_pcs)

		fg_pcs, sfg_pcs, subcon_pcs = item_stock_cache[item_code]
		pending_pcs = round(g["pending_so_qty"], 2)
		fg_pcs = round(fg_pcs, 2)
		sfg_pcs = round(sfg_pcs, 2)
		subcon_pcs = round(subcon_pcs, 2)
		total_stock = round(fg_pcs + sfg_pcs + subcon_pcs, 2)
		net_required = round(max(pending_pcs - total_stock, 0.0), 2)
		asking_rate = round(net_required / days_left, 2) if net_required > 0 else 0.0
		pct_stock = round((total_stock / pending_pcs) * 100.0, 1) if pending_pcs > 0 else 0.0

		if only_shortage and net_required <= 0:
			continue

		result.append({
			"item_code": item_code,
			"item_name": g["item_name"],
			"customer_name": g["customer_name"],
			"pending_so_qty": pending_pcs,
			"stock": fg_pcs,
			"sfg_stock": sfg_pcs,
			"qty_at_subcon": subcon_pcs,
			"total_stock": total_stock,
			"net_required": net_required,
			"asking_rate": asking_rate,
			"pct_stock": pct_stock,
		})

	result.sort(key=lambda x: (-x["net_required"], x["item_code"], x["customer_name"]))
	return result
