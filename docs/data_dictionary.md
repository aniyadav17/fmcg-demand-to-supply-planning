# Data dictionary

All files are CSV, UTF-8, comma-separated. Weeks are numbered 1–26 from Monday 04-Jan-2027.
Quantities are in the item's unit of measure (`pcs` or `kg`); values are in INR at standard cost
unless stated.

## data/master — master data

| File | Grain | Key columns |
|---|---|---|
| `items.csv` | one row per item (107) | `item_code`, `item_type` (Finished good / Bulk / Packaging / Raw material), `status`, `uom`, `make_buy`, `supplier_code`, `work_centre`, `low_level_code`, `abc_class`, `lead_time_weeks`, `lot_rule` (BATCH, MOQ_MULT, POQ), `lot_qty`, `moq`, `order_multiple`, `poq_weeks`, `safety_stock_weeks` (FG), `safety_stock_qty` (bought items), `yield_pct`, `std_cost`, `unit_price` (FG distributor price), `pack_size`, `units_per_shipper`, `avg_weekly_usage_est` |
| `bom.csv` | one row per parent–child link (174) | `parent_item`, `child_item`, `qty_per` (per 1 parent unit), `scrap_pct` |
| `suppliers.csv` | one row per supplier (12) | `supplier_code`, `supplier_name`, `country`, `lead_time_weeks`, `on_time_pct`, `in_full_pct`, `import_flag` |
| `work_centres.csv` | one row per vessel or line (6) | `work_centre`, `wc_type`, `nominal_units_per_min`, `oee`, `batch_size_kg`, `hours_per_batch`, `setup_hours_per_order`, `hours_per_week` |
| `routing.csv` | one row per made item | `item_code`, `work_centre`, `run_rate_per_hour` (lines) or `batch_size` + `hours_per_batch` (vessels), `setup_hours` |
| `capacity_calendar.csv` | work centre × week | `available_hours`, `note` (Holi, maintenance) |
| `regions.csv` | 4 sales regions | `region` |

## data/input — the "ERP extract" at the run date

| File | Grain | Key columns |
|---|---|---|
| `sales_history.csv` | month × FG × region, Jan-2024 to Dec-2026 | `qty`, `net_value` |
| `stock_on_hand.csv` | item | `on_hand_qty`, `stock_value` |
| `open_purchase_orders.csv` | open PO | `po_number`, `item_code`, `supplier_code`, `qty`, `original_due_week`, `due_week` (current supplier date), `note` |
| `open_production_orders.csv` | released FG order (weeks 1–2) | `prod_order`, `item_code`, `qty`, `due_week` |
| `customer_orders.csv` | FG × week (weeks 1–4) | `qty` booked |
| `forecast_overrides.csv` | FG × month | `override_pct`, `reason_code`, `owner`, `comment` |

## data/output — planning results

| File | Grain | What it holds |
|---|---|---|
| `fact_forecast.csv` | FG × month × method | holdout forecasts of every method (with actuals) and the future forecast; `selected` marks the chosen method |
| `fact_forecast_accuracy.csv` | FG × method | `wape`, `mape`, `bias_pct` (forecast − actual, ÷ actual), `selected` |
| `fact_forecast_value_add.csv` | FG with a past override | WAPE of statistical vs consensus forecast, `fva_pts` (> 0 = override helped) |
| `fact_consensus_forecast.csv` | FG × month (Jan–Jul 2027) | `stat_forecast`, `override_pct`, `reason_code`, `consensus_forecast`, `consensus_value` |
| `fact_weekly_forecast.csv` | FG × week | consensus forecast split into weeks |
| `fact_mps.csv` | FG × week | forecast, orders, demand used, firm receipts, `mps_receipt`, `mps_release`, `projected_available`, `safety_stock`, `atp`, `fence` |
| `fact_mrp.csv` | bulk/packaging/raw × week | `gross_requirement`, `scheduled_receipt` (after reschedule), `scheduled_receipt_original`, `net_requirement`, `planned_receipt`, `planned_release`, `past_due_release`, `projected_balance`, `projected_as_is`, `safety_stock` |
| `fact_planned_orders.csv` | planned order | `order_type` (MPS production / Production / Purchase), `qty`, `release_week`, `due_week`, `past_due_release`, `value` |
| `fact_po_actions.csv` | open PO | `action` (None / Expedite / Defer / Cancel), `suggested_week` |
| `fact_pegging.csv` | component × week × parent order × FG | `req_qty` traced to `fg_item` and `fg_due_week` |
| `fact_rccp.csv` | work centre × week (1–25) | `load_hours`, `available_hours`, `load_pct`, `status` (OK / Tight / Overload) |
| `fact_capacity_load.csv` | order × work centre | hours each order puts on a work centre |
| `fact_exceptions.csv` | action message | `exception_type`, `severity`, `week`, `qty`, `value`, `ref` (order), `message` |
| `dim_week.csv`, `dim_month.csv` | calendar | week labels, start dates, time fence, fiscal year (Apr–Mar); month labels and phase |
