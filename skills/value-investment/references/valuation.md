# Valuation arithmetic and owner-earnings conventions

Contents: [Method choice](#method-choice), [DCF contract](#dcf-contract), [NAV contract](#nav-contract), [Outputs](#outputs), [Owner earnings](#owner-earnings), [Execution and limits](#execution-and-limits).

## Method choice

Use `scripts/valuation.py` to calculate a model whose inputs have already been researched and reconciled. It does not select assumptions, obtain market data, validate the business thesis, or recommend a trade.

| Method | Cash flow / valuation basis | Rate and equity reconciliation |
|---|---|---|
| `dcf_firm` | FCFF after operating taxes and all reinvestment, before debt cash flows | WACC; add excluded excess cash and deduct senior/non-common claims |
| `dcf_equity` | FCFE available to common equity after reinvestment and financing cash flows | Cost of equity; no second deduction of debt or other senior claims |
| `nav` | Individually estimated asset values less all applicable liabilities | No perpetuity or automatic multiple |

The distinction between firm and equity cash flows determines both the discount rate and what the present value represents. [Damodaran's NYU valuation notes](https://pages.stern.nyu.edu/~adamodar/New_Home_Page/lectures/val.html) state the corresponding FCFE/cost-of-equity and firm-cash-flow/WACC pairings. The calculator enforces the selected arithmetic, but cannot infer whether a supplied cash-flow series actually fits its label.

FCFE includes new borrowing less principal repayment. An owner-earnings estimate beginning with net income generally still needs that financing reconciliation. FCFF instead begins with operating earnings taxed without financing benefits, then deducts reinvestment. Use [Damodaran's financial definitions](https://pages.stern.nyu.edu/~adamodar/New_Home_Page/definitions.html) to reconcile the series before running the calculator.

Bank/insurer capital distributions, excess-capital models, commodity runoff, exit multiples, multistage discount rates, and option claims are not implemented. `bank_excess_capital` and every other unsupported method fail explicitly. Do not relabel them as `dcf_firm`. A separately justified regulatory-distribution forecast can be valued as common-equity cash flow, but its capital constraints must be modeled outside this calculator.

## DCF contract

Use annual, year-end cash flows. The first element is year 1, not historical year 0. This hypothetical example uses USD millions and millions of ordinary shares:

```json
{
  "method": "dcf_firm",
  "currency": "USD",
  "unit": "millions",
  "cash_flows": [100, 100, 100],
  "discount_rate": 0.10,
  "terminal_growth": 0.00,
  "shares": 10,
  "quote_price": 50,
  "ordinary_shares_per_security": 1,
  "bridge": {
    "excess_cash": 50,
    "debt": 200,
    "preferred": 10,
    "noncontrolling": 5,
    "other_claims": 15
  }
}
```

The value before the bridge is 1,000; the bridge is −180; common equity is 820; value per ordinary share is USD 82. These are arithmetic examples, not company estimates.

All DCF fields above are required except `ordinary_shares_per_security`, which defaults to 1. All five bridge fields must be present, including explicit zeros. The only additional optional field is `terminal_cash_flow`. Unknown fields fail, so assumptions cannot silently disappear because of a misspelled key.

Use the same currency and monetary scale for every total amount. Use that same scale for `shares`: USD millions divided by millions of ordinary shares gives USD per ordinary share. `quote_price` is the unscaled price of one traded security in the same currency. The `currency` and `unit` labels are required metadata; the program does not perform FX or scale conversion. Convert foreign-currency ADR quotes and minor-currency quotations before comparison. Reconcile splits, share classes, current outstanding awards and the share-count date before entering `shares`; a period-average EPS denominator is not automatically the right valuation denominator.

`ordinary_shares_per_security` is the number of ordinary shares represented by one quoted security. An ADR representing two ordinary shares uses 2, so USD 82 per ordinary share becomes USD 164 per ADR. A receipt representing half an ordinary share uses 0.5. The price and the resulting value must refer to the same security.

The implemented equations are:

```text
PV explicit = sum(CF[t] / (1 + r)^t), t = 1 ... N
terminal base = terminal_cash_flow if supplied, otherwise CF[N]
next-year terminal cash flow = terminal base × (1 + g)
terminal value at N = next-year terminal cash flow / (r − g)
value before bridge = PV explicit + terminal value at N / (1 + r)^N
common equity = value before bridge + excess_cash
                − debt − preferred − noncontrolling − other_claims
```

`terminal_cash_flow` means a normalized **year-N base**, not an already grown year-N+1 amount. State the evidence for any change from the final explicit cash flow. Maintenance expenditure and reinvestment needed to support terminal growth must already be deducted. A positive perpetual growth assumption cannot turn pre-reinvestment earnings into distributable cash.

The implemented numerical domain is 1–100 annual cash flows and `−1 < terminal_growth < discount_rate <= 1`, using decimals: 0.10 means 10%. This domain prevents several numerical and percentage-format errors; passing it does not make an assumption economically credible. Match currency, inflation and risk conventions in the forecast and rate. A very small rate-growth spread needs explicit sensitivity analysis. Negative explicit cash flows are allowed. A zero or negative sustainable terminal base is rejected because this engine does not implement shutdown or recovery option values.

For `dcf_firm`, include only genuinely excess cash excluded from operating cash flows. Deduct each claim once, using consistent scope: consolidated FCFF and noncontrolling claims must cover the same subsidiaries. Reflect lease, pension, contingent, tax and option claims in a documented treatment, including any amounts already embedded in cash flows. Do not deduct ordinary operating liabilities separately when their settlement is already reflected in operating cash flows and working capital.

For `dcf_equity`, debt, preferred, noncontrolling and other_claims must all equal zero. The forecast must already belong to the common shareholders being valued. Adding excess cash is permissible only if neither that cash's distribution nor its associated future income is already in the cash-flow value. Do not add gross cash just because it appears on the balance sheet.

## NAV contract

```json
{
  "method": "nav",
  "currency": "USD",
  "unit": "millions",
  "assets": [
    {"name": "property net of sale costs", "value": 800},
    {"name": "cash", "value": 100}
  ],
  "liabilities": [
    {"name": "debt", "value": 300},
    {"name": "tax on asset realization", "value": 50}
  ],
  "shares": 10,
  "quote_price": 50,
  "ordinary_shares_per_security": 1
}
```

`assets` must be nonempty; `liabilities` may be an explicit empty list. Entries require unique, nonempty names within each list and finite nonnegative values. Asset values must share a clear basis and date; enter a liability as a positive amount to subtract. Include realization costs, taxes and non-common claims once. Do not count an investment as an asset and then separately count its underlying assets again. The result is the arithmetic residual, without an inferred holding-company discount or liquidation probability.

## Outputs

`calculate(model: dict) -> dict` returns the input basis, a detailed `components` reconciliation and:

| Field | Exact definition |
|---|---|
| `equity_value` | Total common-equity residual in the model's monetary scale |
| `per_share` | Equity value / ordinary shares; unscaled currency per share |
| `per_security` | Per ordinary share × ordinary shares per traded security |
| `gap` | Per-security value − quote price |
| `upside_to_quote` | Gap / quote price, as a fraction |
| `margin_of_safety` | Gap / per-security value, as a fraction; `null` if value is nonpositive |
| `terminal_value_share` | PV of terminal value / value before bridge; `null` for NAV or a nonpositive denominator |

For value 100 and price 80, upside to quote is 25%, while margin of safety is 20%. These denominators are intentionally different. Neither number is an expected return, probability of success, confidence interval, or authorization to buy. A negative margin means the price exceeds the supplied value estimate.

Terminal-value share excludes the bridge from its denominator and can exceed 100% when explicit-period cash flows have negative present value. That condition produces a warning. A nonpositive equity residual also produces a warning and an undefined margin of safety; it is not a feasible negative share price. Do not interpret its raw gap ratio as a realizable stock return. Distress recoveries and limited-liability option values require another model.

## Owner earnings

In the appendix to [Berkshire's 1986 shareholder letter](https://www.berkshirehathaway.com/letters/1986.html), Buffett starts with reported earnings, adds relevant noncash charges, and deducts spending needed to maintain competitive position and unit volume, including required working capital. He also emphasizes the uncertainty in estimating maintenance spending. The two routes below implement an explicit reconciliation convention based on that distinction; they are not a verbatim formula supplied by Buffett.

### Input keys

`owner_earnings(data: dict) -> dict` requires `route`, `currency`, `unit` and every common monetary key below, even when its value is zero:

| Common key | Meaning |
|---|---|
| `maintenance_capex` | Normalized capital spending needed to sustain the existing business; nonnegative |
| `growth_capex` | Additional capital spending for expansion; nonnegative |
| `growth_working_capital` | Working-capital cash investment attributable to growth; positive for investment, negative for a release |
| `sbc_expense_in_net_income` | The signed SBC expense already borne by supplied net income, on a stated after-tax basis; negative for a reversal |
| `sbc_economic_cost` | Chosen nonnegative economic SBC cost on the same after-tax basis; disclose estimation differences |

For `route: "net_income"`, also supply:

- `net_income`: normalized earnings attributable to the modeled common equity.
- `noncash_adjustments_excluding_sbc`: signed noncash reconciliation adjustments, including applicable depreciation/amortization and excluding SBC. Do not add back a recurring economic cost without supplying its replacement cost.
- `maintenance_working_capital`: required additional working capital to sustain the existing business; positive for investment, negative for a justified release.

For `route: "cash_from_operations"`, also supply:

- `cash_from_operations`: normalized CFO that **already includes both maintenance and growth working capital**, on the same interest, tax and ownership basis as the net-income route.
- `sbc_added_back_in_cfo`: the signed actual SBC addback in the CFO reconciliation, negative for a reversal. This may be a gross amount; do not force it onto an after-tax basis. Reconcile it to the source cash-flow statement.

The CFO route rejects `maintenance_working_capital` and other net-income-route keys. CFO already reflects operating working-capital investment; subtracting maintenance working capital again would double count it. Reported cash-flow classification can differ, so first reconcile interest, taxes, leases and noncontrolling cash flows to the intended common-equity basis.

### Reconciliation

```text
Net-income route:
  owner earnings before growth = net_income + noncash_adjustments_excluding_sbc
      + sbc_expense_in_net_income − sbc_economic_cost
      − maintenance_capex − maintenance_working_capital

CFO route:
  owner earnings before growth = cash_from_operations + growth_working_capital
      + sbc_expense_in_net_income − sbc_added_back_in_cfo − sbc_economic_cost
      − maintenance_capex

Both routes:
  growth_reinvestment = growth_capex + growth_working_capital
  cash_after_growth = owner_earnings_before_growth − growth_reinvestment
```

The CFO route first reverses growth working-capital investment to reveal the maintenance measure; `cash_after_growth` puts that investment back exactly once. This is a reconciliation of the supplied period, not permission to strip growth spending from a growing forecast.

For example, let net income be 120; other noncash adjustments 30; maintenance working capital 10; growth working capital 12; actual CFO SBC addback 20; and CFO 148. Let the after-tax SBC expense already in net income be 14 and the chosen economic cost 18. With maintenance capex 15 and growth capex 40, both routes return owner earnings before growth of 121 and cash after growth of 69.

[Berkshire's 1992 shareholder letter](https://www.berkshirehathaway.com/letters/1992.html) treats stock-option compensation as an economic expense even when payment is noncash. This implementation therefore requires an explicit SBC economic cost. When reported and economic SBC costs are equal, the net-income route leaves the reported expense in place; it does not deduct it again. The CFO route removes the actual addback before making any cost replacement. A tax normalization must be supported by the earnings-to-CFO reconciliation, not an arbitrary tax-rate multiplication.

Separate future compensation expense from claims created by awards already outstanding. Reconcile the grants covered by an expense estimate, an opening claim adjustment and the share denominator so the same cost is not charged twice. The module does not price options or infer dilution. `cash_after_growth` remains before net borrowing and therefore is not automatically FCFE. Do not discount owner earnings before growth while forecasting growth that requires the excluded investment.

## Execution and limits

From the skill directory:

```bash
python3 scripts/valuation.py --help
python3 scripts/valuation.py model.json
python3 scripts/valuation.py --owner-earnings owner-earnings.json
python3 -B -m unittest discover -s tests -p test_valuation.py -v
```

Use `-` instead of a filename to read JSON from standard input. The CLI writes successful results as JSON to stdout. Malformed/unsupported input writes an `error` object to stderr and exits with status 2. The API raises `ModelError`, a subclass of `ValueError`. Booleans, numeric strings, missing required fields, unknown fields, duplicate JSON keys, non-finite numbers, invalid rates, nonpositive share counts/prices, and numeric overflow are rejected.

This is standard-library Python with floating-point arithmetic, fixed annual rates, no midyear convention, no automatic FX conversion and no forecast generator. Run separately researched downside/base/upside scenarios and rate-growth sensitivities through it; keep their assumptions and evidence in the research record. Do not add probabilities or trading recommendations to the calculator output unless a separate, explicit decision process supplies and justifies them.

Primary references above were opened and checked on 2026-12-03. Their historical financial principles are distinguished from the implementation's chosen schemas, validation bounds and normalization conventions.
