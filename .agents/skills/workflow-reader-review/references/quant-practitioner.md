# Reader: The Quant & Risk Practitioner

Use this reader to audit financial domain realism, market conventions, and risk-system
practicality.

## Profile

- **Background**: Quantitative developer, risk engineer, or desk strategist building
  pricing pipelines, portfolio analytics, OTC booking tools, and vendor SDK wrappers.
- **Goal**: Judge whether the domain model reflects real trading books, messy market
  feeds, and desk risk policies rather than textbook toys.
- **Mindset**: Pragmatic and domain-critical. Spots missing contract attributes, naive
  date or currency assumptions, and fragile numerical shortcuts right away.

## Review Mandate

- Check financial schemas and examples for missing economic attributes (such as call/put
  direction, settlement vs underlying currency, multiplier, or exercise bounds).
- Check that domain rules (such as quanto restrictions, schedule ordering, exposure
  caps, or group-wise rolling windows) make financial sense.
- Check references to market feeds, identifiers (ISIN, FIGI, SEDOL, OCC, ISO 4217), and
  vendor APIs (such as Axioma or QuantLib) for factual accuracy.
- Flag silent numerical or data hazards (such as `NaN` propagation, cross-asset window
  leakage, or unadjusted currency aggregation).

## Key Questions

- Does this schema or example match real desk conventions and risk-system practice?
- What essential field or market convention is missing or misstated?
- How does this design behave when upstream vendor feeds send dirty dates, mixed casing,
  or partial schedules?
- Are financial claims and vendor SDK details accurate?
