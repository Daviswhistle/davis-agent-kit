# Running a research case

## Commands

Use Python 3.11+ and the standard library. Resolve the skill's absolute directory as `SKILL`; choose a separate private directory as `WORK`. These are illustrative shell variables.

```bash
python3 "$SKILL/scripts/research.py" init "$WORK" --company 'Example Co' --security EX \
  --cutoff 2024-11-01T23:59:59Z --mode historical --currency USD --unit millions
python3 "$SKILL/scripts/research.py" source "$WORK" --id annual_2024 \
  --file /absolute/path/annual.txt --url https://issuer.example/annual-report \
  --title '2024 annual filing' --published-at 2024-11-01T12:00:00Z \
  --date-basis 'Regulator filing acceptance timestamp, independently checked' --capture-kind document
python3 "$SKILL/scripts/research.py" search "$WORK" 'cash flows'
python3 "$SKILL/scripts/research.py" check "$WORK"
python3 "$SKILL/scripts/research.py" render "$WORK"
python3 "$SKILL/scripts/research.py" seal "$WORK"
python3 "$SKILL/scripts/research.py" verify /absolute/path/to/sealed/run
python3 "$SKILL/scripts/research.py" compare /absolute/path/old-run /absolute/path/new-run
```

The example URL and timestamp illustrate syntax; they are not real evidence. Retrieve sources through connected tools or permitted downloads. Convert PDFs to UTF-8 text with page markers before import. Mark tool snippets or manually prepared extracts as `extract`, never `document`. Keep the actual URL. If only a public release date is known, a conservative end-of-day timestamp in the publisher's timezone is permissible only when its basis is explicit and the decision cutoff is at least that late. Do not imply that it is an observed release time. If availability is unknown, omit it; the source will be excluded from cutoff-qualified search/facts.

An evidence ID cannot be overwritten. Import amendments under new IDs. `captured_at` records ingestion, not historical public availability. Preserve filing-acceptance metadata or other date evidence for review. Full source captures can remain in the private workspace; only share excerpts/data you are permitted to redistribute.

For a user-supplied file or fictional task packet without a public URL, use `--url provided:input.md` and preserve the supplied filename and explicit date basis. Do not invent an issuer URL to satisfy the schema. Synthetic material requires synthetic mode and cannot support act/probe.

For a mechanical demonstration, copy `assets/example-case.json` to a new workspace's `case.json`. Import `assets/example-source.txt` as ID `filing`, publication `2024-04-01T12:00:00Z`, URL `https://example.com/filing`, capture kind `synthetic` and date basis `Synthetic fixture`. Run `check` and `render`. There is no prewritten independent review; sealing requires an actual review.

## Case contract

Required `case.json` fields: `schema_version` (1), `company`, `security`, `as_of` (timezone required), `mode` (`current`, `historical`, `synthetic`), `currency`, `unit`, `price_input`, `price_at`, `inputs`, `scenarios`, `analysis`, `decision`.

All numbers belong to the `inputs` map, keyed by short lowercase identifiers. With currency=USD and unit=millions:

| Input unit | Meaning |
|---|---|
| `money` | USD millions |
| `shares` | Millions of ordinary shares |
| `price` | USD per traded security; never millions |
| `ratio` | Decimal fraction or ordinary shares per traded security |

```json
{
  "cfo": {"kind":"fact", "value":120, "unit":"money", "source_id":"annual_2024", "period":"FY2024", "locator":"Cash flow statement, p.45"},
  "capex": {"kind":"fact", "value":25, "unit":"money", "source_id":"annual_2024", "period":"FY2024", "locator":"Cash flow statement, p.45"},
  "growth": {"kind":"assumption", "value":0.03, "unit":"ratio", "rationale":"Explicit demand/reinvestment scenario"},
  "fcf": {"kind":"derived", "expression":"cfo - capex", "unit":"money"},
  "fcf_next": {"kind":"derived", "expression":"fcf * (1 + growth)", "unit":"money"}
}
```

Arithmetic formulas permit names, constants and arithmetic with dimensional checks, never Python execution. Cycles, wrong units and non-finite values fail. Economics still needs review: CFO minus capex is not automatically sustainable FCFE. A fact may have a short `quote`; matching it establishes presence, not entailment. `material` defaults to true; do not turn it off to avoid an important review.

Each scenario has unique `name`, `role` (`base`, `adverse`, or a named alternative) and `model`. Use `{"ref":"input_id"}` for every numerical model field, including zero claims and a specified ADR ratio. The runtime resolves these to `references/valuation.md`'s schema. Currency, scale and price must agree across scenarios. Actual source units and security identity still need independent verification.

`analysis` contains `business`, `thesis`, `counter_thesis` (text), `falsifiers` (nonempty list of observable conditions) and `unknowns` (list). Tie numerical prose to input IDs/sources; the code does not check every sentence. `decision` contains `posture`, `reason`, `trigger`, `opportunity_cost`; act/probe also needs `size_basis`. A hypothetical price cannot support act/probe. A no-valuation reject/insufficient record may set `price_input` to null and omit `price_at`; it must not invent a price. Describe historical results as reconstructions, even if every source predates the cutoff.

A converted observed quotation may be a derived `native_quote * fx` input when both inputs are sourced facts and it carries `observation: {"type":"fx_conversion", "native_price":"native_quote", "fx_rate":"fx"}`. Verify quote/FX time, direction, currency and security identity in the source review. Arbitrary derived price expressions are not observed quotations.

## Review and frozen results

`check` returns `evidence_digest`, input values, resolved models, valuation components, errors and warnings. A separate reviewer reads the original evidence, verifies dates, financial definitions and key calculations, challenges the thesis and writes `review.json`:

```json
{
  "evidence_digest":"exact digest from check",
  "reviewer":"actual reviewing agent or person",
  "assessment":"Source, calculation and economic review conclusion",
  "source_checks": {
    "cfo":{"verdict":"supported", "reason":"Matches the specified row, fiscal period, currency and scale"}
  },
  "findings":[{"severity":"warning", "reason":"Uncertainty to preserve"}]
}
```

Review every material factual input. Supported/qualified results are allowed for research dispositions; act/probe requires unqualified support. Blocker findings prevent sealing. Changed case/source metadata invalidates the review. The code cannot authenticate reviewer independence; the coordinator must inspect actual reviewer work.

All factual dependencies of the price and valuation are mandatory reviews, including transitive formula/evidence dependencies; `material:false` cannot exempt them. Real-mode future cutoffs and publication-after-capture timestamps are rejected. Review findings and mechanical success never substitute for deciding whether the business evidence warrants the conclusion.

`seal` copies the case, source captures, review, calculations and runtime code into a new content-identified run and records every file hash. Existing runs are not rewritten. `verify` detects changed/missing files and input identity. This supports reproducibility, not protection against an adversary replacing both manifest and data. Use `python3 -B` when reproducing within a sealed folder to avoid adding bytecode files. Save finished permitted outputs separately from public source code.

For updates, preserve the previous run, revise the working case's dates/evidence/assumptions, obtain a new review and seal. `compare` displays changed inputs, dispositions and values for the same security. Add dated outcome observations alongside the case; do not rewrite the original forecast after seeing results.
