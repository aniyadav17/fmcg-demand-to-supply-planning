# Planner's glossary

| Term | Meaning in this project |
|---|---|
| **S&OP** | Sales and operations planning: the monthly meeting where sales, supply and finance agree one demand plan and check it against supply and capacity. |
| **Statistical forecast** | The forecast a method produces from history alone (here: seasonal naive, 3-month average, Holt, Holt-Winters). |
| **Consensus forecast** | Statistical forecast adjusted by S&OP overrides, each with a reason code and an owner. |
| **Holdout** | Recent months (Jul–Dec 2026) kept out of the fit and used to test each method fairly. |
| **WAPE** | Weighted absolute percentage error: Σ\|actual − forecast\| ÷ Σ actual. Accuracy = 1 − WAPE. |
| **MAPE** | Mean of \|actual − forecast\| ÷ actual per month; overweights small months, so WAPE is the headline. |
| **Bias** | (Σ forecast − Σ actual) ÷ Σ actual. Negative = under-forecasting, positive = over-forecasting. |
| **Forecast value add (FVA)** | WAPE before an override minus WAPE after it. Positive = the override helped. |
| **MPS** | Master production schedule: how much of each finished good to finish each week. |
| **Time fences** | Frozen (weeks 1–2): no changes, only firm orders. Slushy (3–8): changes need approval. Liquid (9+): the plan moves freely. |
| **Demand time fence** | Weeks 1–4: demand = the larger of forecast and booked customer orders. |
| **ATP** | Available to promise: supply in a receipt week not yet taken by customer orders up to the next receipt. Sales can promise it. |
| **Safety stock** | Buffer kept for uncertainty. FG: 1–2 weeks of forecast by ABC class. Bought items: 1.5 weeks of use (3 weeks if imported). |
| **RCCP** | Rough-cut capacity planning: hours the plan needs on each key resource vs hours available. |
| **BOM** | Bill of materials: what goes into one unit of a parent item. |
| **Low-level code** | The deepest level at which an item appears in any BOM. MRP processes items in this order so a shared part is planned once, with all its demand. |
| **Gross requirement** | Total quantity of a component needed in a week, from the planned releases of all its parents. |
| **Scheduled receipt** | An order already placed (open PO or released production order) with a due date. |
| **Net requirement** | Shortfall after on-hand stock and scheduled receipts, measured against safety stock. |
| **Lot sizing** | Turning a net requirement into an order quantity. **BATCH**: whole vessel batches or filling runs. **MOQ_MULT**: at least the MOQ, rounded up to the order multiple. **POQ**: covers the next *n* weeks in one order. |
| **Lead-time offset** | Release date = due date − lead time. |
| **Planned order** | An order MRP proposes; the planner converts it into a real PO or production order when it reaches its release week. |
| **Past-due release** | A planned order whose release date is already in the past: it cannot arrive on time without expediting. |
| **Expedite / Defer / Cancel** | Reschedule messages for open POs: needed earlier, needed 3+ weeks later, or not needed in the horizon. |
| **As-is projection** | Stock + open POs at their current dates, no new orders. A shortage here inside the lead time can only be fixed by expediting. |
| **Pegging** | Tracing a component requirement back to the parent orders and finished goods (and MPS weeks) that caused it. |
| **Yield / scrap** | Bulk yield 97–99 % (mixing loss); filling and packing scrap 0.5–3 % on BOM lines. |
| **OEE** | Overall equipment effectiveness: the share of nominal line speed actually achieved. |
