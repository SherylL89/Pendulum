# Decision center · Builds 13–17

Open /decisions. Use Demo for synthetic exercises, Team for one authorized US online category in USD. Both are shared with members of the signed-in tenant, each with separate history. Viewers can read. No customer records, AI, external orders, price changes or peer benchmarks. Planning is an advisory pilot. Confirm costs, stock, lead times and campaign context independently before acting.

## Try a meeting

1. Start in Demo. SK01 has 77 net sales on 180 units. The gap to 80% is 67 units in five weeks, or 13.4 per week versus six recently. Holding pace leaves 49 at clearance.
2. Compare 10% off ($151.20) with holding $168. The lower price earns $89.20 per unit. Matching $5,724 of gross profit requires 65 units instead of 54. At 20% off the margin misses the 55% floor. Change the floor to 60% to see 10% blocked too.
3. Select SH02. Need is 60 units. A $2,000 budget allows four packs of 12 at $40 each. Recording 48 reserves $1,920. Cancelling releases it. Executed spend continues to count toward the cumulative plan budget.
4. Record a reason, owner and review date. Confirm an action only after it happens outside Pendulum. For a same-day synthetic exercise choose today, then enter the observed totals through today. Compare net units against the saved daily pace times inclusive UTC days. Record confounders such as marketing or stockouts. Variance cannot establish causation.

## Team import

Download the CSV header from the API columns. Upload a complete replacement of the active snapshot with up to 200 unique styles and 250,000 characters. Previous imports stay in the event history. Use one category, season, channel and observation date per file. Use a stable SKU per style and omit personal information. The required fields are sku, name, as_of (YYYY-MM-DD) and pace (recent net units per week, already adjusted for returns). Include every column and leave unknown values blank. Zero means measured zero.

- price and cost are current ticket and landed unit cost in USD.
- opening, receipts, sold, returns and restocked cover the same period. Gross sold less returns gives net sales. Opening plus receipts less gross sold plus sellable restocked returns must equal closing stock. No transfers or other adjustments are modeled.
- inbound counts confirmed units due by the next possible delivery. lead_days is time to that delivery. pack and minimum are order quantities in units. protected and campaign use yes or no. Protection blocks markdowns. Campaign is buyer context only.
- Snapshots older than seven days lock scenarios. Enter minimum gross margin, sell-through target with milestone date, final clearance date and optional cumulative buying budget. The target is optional for scenario calculation. Reorders also need lead time, pack, minimum and budget.

Projection assumes constant pace, rounds demand up and caps sales at available supply including inbound. It ignores intra-window timing, demand lift, taxes and overhead. Break-even is the whole units needed to match hold gross profit. Reorder uses projected stock at delivery and remaining selling days. Check committed orders against newer imports. This is a single-style calculation, without automated portfolio allocation or demand forecasting.

## Operations

Run alembic upgrade head (0016_decisions). A separate application role needs SELECT and INSERT on planning_events with the tenant context set. Treat uploaded costs and decision logs as confidential. Arrange retention and deletion before broader rollout. Strategy, upload, decision, execution and outcome events are append-only through the API. GET /planning/{mode} returns the current revision. Each POST requires that revision and returns updated state. Reload after 409. The mode is demo or team. See apps/api/planning.py for payloads. No recurring job is required.

Pilot limits include a shared plan per mode, manual owner and execution confirmation, fixed markdown steps and no separate approval workflow. Validate with two weekly cycles before relying on reorder quantities. Build 18 remains deferred.
