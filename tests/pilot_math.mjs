import assert from "node:assert/strict";
import { snapshot, results, decode, ratio } from "../web/pilot/math.ts";
const min = 10n ** 24n;
const group = (arm, cost) => ({
  arm,
  cases: 10,
  solved: 10,
  mature: 10,
  repeats: 1,
  zero_cost: 0,
  cost_minor_exact: String(cost),
  line: "should-be-left-out",
});
const u = group("usual", 10n * min),
  a = group("assisted", 9n * min);
const scenario = (left = u, right = a) =>
  snapshot(
    {
      period: "2026-02-01",
      as_of: "2026-03-08T10:11:12Z",
      groups: [left, right, group("standard", 98237)],
    },
    { code: "TST", digits: 2, registered_at: "omitted" },
    false,
  );
const base = scenario();
assert.deepEqual(results(base), {
  costMet: true,
  repeatsMet: true,
  reserve: 0n,
  saving: "10",
  delta: "0",
  pending: 0,
  open: 0,
  zero: 0,
});
assert.deepEqual(decode(JSON.stringify(base, null, 2)), base);
assert.equal(base.month, "2026-02");
assert.equal(JSON.stringify(base).includes("should-be-left-out"), false);
assert.equal(JSON.stringify(base).includes("omitted"), false);
assert.equal(JSON.stringify(base).includes("98237"), false);
assert.equal(JSON.stringify(base).includes("standard"), false);
const over = results({ ...base, extra: "1" });
assert.equal(over.costMet, false);
assert.equal(over.saving, "<10");
assert.equal(over.reserve, -1n);
const under = results(
  scenario(u, { ...a, cost_minor_exact: String(9n * min - 1n) }),
);
assert.equal(under.reserve, 1n);
assert.equal(under.costMet, true);
const missing = results(scenario({ ...u, solved: 0, mature: 0, repeats: 0 }));
assert.equal(missing.repeatsMet, null);
assert.equal(missing.costMet, null);
assert.equal(missing.reserve, null);
assert.equal(missing.open, 10);
assert.equal(
  results(scenario({ ...u, cost_minor_exact: "0", zero_cost: 10 })).costMet,
  null,
);
assert.equal(
  results(scenario(u, { ...a, cost_minor_exact: "0", zero_cost: 10 })).saving,
  "100",
);
assert.equal(
  results(scenario({ ...u, repeats: 0 }, { ...a, mature: 8 })).delta,
  "12,5",
);
assert.equal(
  results(scenario({ ...u, repeats: 0 }, { ...a, mature: 8 })).pending,
  2,
);
assert.equal(results(scenario({ ...u, repeats: 0 })).repeatsMet, false);
assert.equal(results(scenario({ ...u, mature: 2 })).repeatsMet, true);
assert.equal(ratio(1n, 10n ** 16n), ">0");
assert.equal(ratio(-1n, 10n ** 16n), "<0");
for (const v of [
  null,
  {},
  [],
  { ...base, info: {} },
  { ...base, extra: "1" },
  { ...base, source: "scenario" },
  { ...base, month: "2026-13" },
  { ...base, instant: "2026-02-29T00:00:00.000Z" },
  { ...base, unit: { code: "AAA", digits: 5 } },
  { ...base, unit: { code: "=", digits: 2 } },
  { ...base, groups: { ...base.groups, standard: {} } },
])
  assert.throws(() => decode(JSON.stringify(v)));
for (const changes of [
  { zero: 11 },
  { cost: "-1" },
  { cost: "0" },
  { cost: 15 },
  { cost: "00" },
  { cost: "1e5" },
  { mature: 11 },
  { repeats: 11 },
  { cases: 9 },
  { solved: 11 },
  { solved: 9 },
  { cases: 1.5 },
  { cases: Number.MAX_SAFE_INTEGER + 1 },
  { cases: "10" },
  { extra: "1" },
]) {
  const altered = {
    ...base,
    groups: { ...base.groups, usual: { ...base.groups.usual, ...changes } },
  };
  assert.throws(() => decode(JSON.stringify(altered)));
}
assert.throws(() =>
  decode(
    JSON.stringify(base).replace('"extra":"0"', '"extra":"1","extra":"0"'),
  ),
);
let tested = 0;
for (let us = 1; us <= 27; us++)
  for (let as = 1; as <= 21; as++)
    for (let uc = us; uc < 300; uc += 27) {
      const limit = BigInt(uc * 9 * as) / BigInt(us * 10);
      if (limit <= BigInt(as)) continue;
      for (const delta of [-1n, 0n, 1n]) {
        const ac = limit + delta;
        const trial = results(
          scenario(
            {
              ...u,
              solved: us,
              cases: us,
              mature: us,
              cost_minor_exact: String(uc),
            },
            {
              ...a,
              solved: as,
              cases: as,
              mature: as,
              cost_minor_exact: String(ac),
            },
          ),
        );
        assert.equal(trial.costMet, Number(ac) * 10 * us <= uc * 9 * as);
        assert.equal(trial.reserve, -delta);
        tested++;
      }
    }
console.log(
  "Калькулятор пилота · проверены пороговые суммы",
  tested,
  "· границы, отсутствие наблюдений, округление, изоляция данных",
);
