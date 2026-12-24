import test from "node:test";
import assert from "node:assert/strict";
import {
  simulate,
  methods,
  validate,
  predict,
  inventory,
  styles,
  channels,
  weekDate,
} from "../src/app/forecast/model.ts";

const weekly = (normal, n = 156) => Array.from({ length: n }, () => ({ normal, promo: false }));
const plan = [false, true, false, false];

test("three years across every style and channel reconcile against physical inventory", () => {
  assert.equal(styles.length, 50);
  assert.equal(channels.length, 2);
  assert.deepEqual(simulate(6, 0), simulate(6, 0));
  let returns = 0,
    constrained = 0,
    lost = 0,
    missing = 0;
  for (const style of styles.keys())
    for (const channel of channels.keys()) {
      const { days, history, truth } = simulate(style, channel);
      assert.equal(days.length, 1096);
      assert.equal(history.length, 156);
      assert.equal(truth.length, 156);
      days.forEach((row, d) => {
        assert.equal(row.length, 3);
        row.forEach((x, i) => {
          if (!x) {
            missing++;
            return;
          }
          returns += x.returns;
          constrained += Number(x.constrained);
          const prev = days[d - 1]?.[i];
          if (prev) assert.equal(prev.closing + x.returns + x.receipt, x.sales + x.closing);
          assert.ok(x.closing >= 0);
          const order = days[d - 7]?.[i];
          if (order) assert.ok(x.returns <= order.sales);
        });
      });
      truth.forEach((target, i) => {
        const week = days.slice(4 + 7 * i, 11 + 7 * i).flat();
        if (week.includes(null)) return;
        const sales = week.reduce((n, x) => n + x.sales, 0);
        assert.ok(sales <= target);
        lost += target - sales;
        if (!week.some((x) => x.constrained)) assert.equal(sales, target);
      });
    }
  assert.ok(returns && constrained && lost && missing);
});

test("missing and constrained history are unknown, including new and retired styles", () => {
  for (const id of [47, 48, 49]) {
    const { history } = simulate(id, 0);
    for (const m of methods) assert.equal(predict(history, m, plan), null);
  }
  assert.equal(simulate(49, 0).discontinued, true);
  assert.equal(simulate(47, 0).onHand, null);
  const h = weekly(10);
  h[104].normal = null;
  assert.equal(predict(h, methods[1], plan), null);
  assert.equal(predict([...weekly(null, 4), ...weekly(10, 4)], methods[0], plan)[0].units, 10);
});

test("seasonal lag, promotion and recent average use only past observations", () => {
  const h = weekly(20);
  h[104].normal = 8;
  assert.deepEqual(
    predict(h, methods[1], plan).map((x) => x.units),
    [8, 27, 20, 20],
  );
  assert.deepEqual(
    predict(h, methods[0], plan).map((x) => x.units),
    [20, 27, 20, 20],
  );
  for (const m of methods) {
    const history = weekly(20, 108);
    const target = Array(108).fill(25);
    const score = validate(history, target, m, 4);
    assert.deepEqual(score, { n: 4, attempts: 1, mae: 5, wape: 0.2, bias: -5, coverage: 0 });
    history.fill({ normal: 999, promo: false, receipt: 5000 }, 104);
    assert.deepEqual(validate(history, target, m, 4), score);
  }
});

test("zero demand is observed, WAPE is undefined, unscored windows stay empty", () => {
  const truth = Array(156).fill(0);
  for (const m of methods)
    for (const h of [4, 8, 12]) {
      const score = validate(weekly(0), truth, m, h);
      assert.equal(score.n, (14 - h / 4) * h);
      assert.equal(score.wape, null);
      assert.equal(score.coverage, 1);
      assert.equal(score.mae, 0);
      assert.equal(validate(weekly(null), truth, m, h).mae, null);
    }
});

test("lead time separates lost sales from recoverable shortages and invalid inputs abstain", () => {
  const rows = predict(weekly(10), methods[0], Array(4).fill(false));
  assert.equal(weekDate(1), "2027-01-08");
  const p = inventory(rows, 5, "10", "2");
  assert.equal(p.lost, 15);
  assert.equal(p.reorder, 10);
  assert.deepEqual(
    p.weeks.map((x) => x.shortage),
    [5, 10, 0, 10],
  );
  assert.equal(inventory(rows, 5, "30", "1").reorder, 0);
  assert.equal(inventory(rows, 5, "30", "4").reorder, null);
  for (const inputs of [
    [null, "5", "1"],
    [0, "", "1"],
    [0, "2", ""],
    [1, "-1", "2"],
    [1, "0", "0"],
    [1, "1.2", "3"],
    [1, "0", "13"],
  ])
    assert.equal(inventory(rows, ...inputs), null);
});
