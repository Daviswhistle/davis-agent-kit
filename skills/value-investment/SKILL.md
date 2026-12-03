---
name: value-investment
description: Research and compare equity investments from primary evidence, calculate intrinsic value, challenge the thesis and preserve a reproducible decision. Use for company due diligence, no-brainer opportunity discovery/reassessment, Buffett-derived business analysis, valuation and investment research evaluation. Skip simple financial fact lookups and purely technical trading signals.
---

# Value investment research

Produce a supported investment judgment and its next action. Use original filings, independent business evidence and explicit economics. The Python helpers preserve evidence and calculate; the agent must research, interpret and challenge it. Do not substitute a calculator result, investor reputation or completed checklist for judgment.

## Start with the decision

Identify the security/share class, question, information cutoff, price timestamp, currency, horizon and feasible alternatives. Use the actual request to choose the work:

- Discovery: define the investable universe, search unfamiliar sectors as well as known candidates, compare the best candidates on economics, price, downside and research value. Follow the most valuable unresolved question to a decision. Read `references/research-method.md`.
- Company research: explain who pays, why they stay, competitive response, cash conversion, reinvestment and allocation. Inspect company filings and evidence outside management's story. Resolve the uncertainty that could reverse the decision.
- Reassessment: open the previous sealed case; update facts, price and assumptions while preserving the prior record. New headlines are not required. Use the `compare` command after sealing the updated case.
- Historical learning: read the relevant part of `references/principles.md` and `references/historical-cases.md`; use `assets/source-catalog.json` to retrieve the original. These are verified conditional mechanisms and source locators, not a complete archive or evidence available on every historical date.

## Execute the research

1. Create a private research workspace outside the installed skill/repository. Read `references/workspace.md` for the data contract and commands. Use connected search/filing tools or permitted direct downloads to retrieve original sources; then import UTF-8 text with verified public availability and an explicit document/extract label. Preserve page/table locators and capture hashes. Do not fabricate a publication date from a fiscal year, a signature date or a URL. If the date is unresolved, continue investigating; do not use that source as cutoff-qualified decisive evidence.
2. Record numerical inputs as sourced facts, justified assumptions or explicit arithmetic formulas. Separate monetary scale from per-share price and distinguish actual outstanding shares from weighted-average EPS shares. Case money and ordinary shares use the same scale. Run arithmetic in code.
3. Read `references/valuation.md`; choose FCFE/cost of equity, FCFF/WACC or NAV according to economic claims. The helper supports these three methods. Reconcile cash after growth to the chosen cash-flow definition, working capital, taxes, SBC, financing and restricted cash. For banks and insurers derive distributable equity cash from credit/underwriting economics, required capital and buffers; the equity DCF can discount those checked distributions, not industrial CFO or deposits. Options and distressed recoveries need an appropriate specialist model. Continue research and preserve an evidence-limited disposition when that model is missing.
4. Establish independently supported base and adverse scenarios, the price-implied requirements, the dominant forward view and the strongest competing explanation. Treat valuation ranges and rates as estimates. Do not invent probabilities. Show the important sensitivity and what would change the conclusion.
5. Have a separate reviewer inspect raw evidence and the case, including each material fact's entailment, accounting bridge, uncertainty and competing thesis. Give the reviewer the actual artifacts without a desired conclusion. Record `review.json` against the exact evidence digest; resolve blockers and rerun the review after material edits. If a separate reviewer is unavailable, label a self-review accurately and state the independence gap. Do not claim independent review from a field or a hash alone.
6. Run `check`, render the analysis, then `seal` and `verify`. A seal preserves the case, source captures, review, calculations, runtime code and file hashes. Structural checks do not prove that a quote supports a claim or that a business thesis is right. Do not change inputs to silence a failure; investigate it.

## Decide and deliver

Choose `act`, `probe`, `watch`, `reject` or `insufficient`. Explain the dominant view, opportunity cost, downside mechanism and observable reversal condition. For watch, state an investable price or evidence trigger; for insufficient, identify and pursue the highest-value missing fact. For act/probe, require an observed price, base/adverse scenarios, reviewed evidence and a sizing rationale. If portfolio constraints are unknown, state the sizing dependency instead of inventing an allocation. These dispositions are research conclusions; this skill grants no trading or publishing authority.

Lead the Korean answer with the conclusion, as-of price and the facts that determine the decision. Then explain the business, valuation bridge, countercase, trigger and unresolved issue. Link the source passages and deliver the reproducible case/report through the user's authorized storage. Keep private judgments and downloaded originals out of the public skill repository. Use permitted short excerpts or factual extracts when sharing evidence; source hashes do not authorize redistribution.

For forecasting evaluation, preserve the decision before outcomes arrive, then record dated observations against the original forecast and benchmark. For comparisons of this system's behavior, use `references/evaluation.md`. Do not present a synthetic check, historical replay or small demonstration as investment outperformance.
