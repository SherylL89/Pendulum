# Forecast sandbox · Build 9A

Open `/forecast` for **Demo · Synthetic data**. The page runs in memory. It has no merchant inputs, API calls, persistence, exports, purchasing actions or alert hooks. Reset restores all controls. Navigation and authentication belong to the host app.

## Try a scenario

- Start with Linen Vest online. The eight-week projection shows 2,079 gross units with the Jan 15 promotion. Removing it brings demand to 1,992. Incoming units and lead time affect availability only.
- Set lead time to one week and check the first shortage. Clear incoming units to withhold the stock plan. A delivery at or beyond the horizon leaves no reorder suggestion.
- Try Denim Short for missing weeks, Denim Coat for a cold start and Denim Blazer for retirement. Select Last year on Linen Shirt over 12 weeks to see the seasonal history warning.

## Reproduction and limits

Each style and channel deterministically generates 1,096 days from 2024 through 2026 on selection. Sizes S, M and L have separate inventory. Receipts and restockable returns from sales seven days ago arrive before daily sales. Hidden demand is generated before stock limits fulfillment. Missing records mask observations while inventory continues to move. The first four days initialize inventory ahead of 156 complete Friday–Thursday weeks.

A week requires five days with all sizes observed and none exhausted. The estimator scales those days to seven and removes the simulated promotion effect. Excluding constrained days can understate peaks. The seasonal method needs all corresponding weeks 52 weeks back. Both methods require four usable weeks in the latest eight. Ranges are heuristics. The scenario pools sizes, assumes one scheduled delivery, ignores future returns and excludes safety stock. The suggested quantity fills point-estimate shortages from delivery through the horizon. Earlier lost sales cannot be recovered.

Rolling validation starts after 104 weeks and advances four weeks at a time. Only the promotion schedule is available ahead of each cutoff. Hidden demand scores completed windows, including days with missing observations. Errors use weekly forecast minus demand. WAPE is undefined at zero total demand. Methods can score different subsets and overlapping windows reuse observations. These results test behavior only. Real accuracy requires a separate authorized merchant trial.

Run `node --test tests/forecast.test.mjs` from `apps/web` with Node 24.
