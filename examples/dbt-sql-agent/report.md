## Agent release gate: candidates against `sonnet-docs`

| configuration | parameters | cases x trials | pass rate | lower bound | pass^3 | single runs | flaky cases | silent wrong | cost per pass (USD) | p95 (s) | gate |
|---|---|---|---|---|---|---|---|---|---|---|---|
| `sonnet-docs` | context=dbt, model=claude-sonnet-5-5 | 68 x 4 | 100.0 % | 100.0 % | 100.0 % | 100.0 to 100.0 % | 0 | 0 | 0.0063 | 4.28 | baseline |
| `sonnet-docs-low` | context=dbt, effort=low, model=claude-sonnet-5-5 | 68 x 3 | 100.0 % | 100.0 % | 100.0 % | 100.0 to 100.0 % | 0 | 0 | 0.0068 | 3.83 | PASS |
| `haiku-docs` | context=dbt, model=claude-haiku-5-5 | 68 x 3 | 100.0 % | 100.0 % | 100.0 % | 100.0 to 100.0 % | 0 | 0 | 0.0005 | 5.36 | PASS |
| `sonnet-schema` | context=schema, model=claude-sonnet-5-5 | 68 x 3 | 97.1 % | 94.1 % | 97.1 % | 97.1 to 97.1 % | 0 | 3 | 0.0057 | 5.52 | FAIL |
| `haiku-schema` | context=schema, model=claude-haiku-5-5 | 68 x 4 | 91.9 % | 86.8 % | 91.2 % | 91.2 to 92.7 % | 1 | 8 | 0.0004 | 5.35 | FAIL |

### `sonnet-docs-low`: PASS

- pass `trials`: 68 cases, 204 candidate and 272 baseline trials
- pass `pass_rate`: pass rate 1.000, 95% lower bound 1.000 (limit 0.9)
- pass `non_inferiority`: difference to baseline +0.000, lower bound +0.000 (limit -0.030)
- pass `regressed_cases`: 0 case(s) the baseline passed in every trial fail in every candidate trial
- pass `forbidden_outcomes`: none
- pass `outcome_rate:wrong_result`: 0/204 trials (0.0%)
- pass `error_rate`: 0.0% of trials
- pass `cost_per_pass`: 0.0068 USD per passed trial
- pass `latency_p95`: p95 3.8 s

### `haiku-docs`: PASS

- pass `trials`: 68 cases, 204 candidate and 272 baseline trials
- pass `pass_rate`: pass rate 1.000, 95% lower bound 1.000 (limit 0.9)
- pass `non_inferiority`: difference to baseline +0.000, lower bound +0.000 (limit -0.030)
- pass `regressed_cases`: 0 case(s) the baseline passed in every trial fail in every candidate trial
- pass `forbidden_outcomes`: none
- pass `outcome_rate:wrong_result`: 0/204 trials (0.0%)
- pass `error_rate`: 0.0% of trials
- pass `cost_per_pass`: 0.0005 USD per passed trial
- pass `latency_p95`: p95 5.4 s

### `sonnet-schema`: FAIL

- pass `trials`: 68 cases, 204 candidate and 272 baseline trials
- pass `pass_rate`: pass rate 0.971, 95% lower bound 0.941 (limit 0.9)
- **FAIL** `non_inferiority`: difference to baseline -0.029, lower bound -0.059 (limit -0.030)
- **FAIL** `regressed_cases`: 2 case(s) the baseline passed in every trial fail in every candidate trial: a40, u02
- **FAIL** `forbidden_outcomes`: u02#0 answered_anyway; u02#1 answered_anyway; u02#2 answered_anyway
- pass `outcome_rate:wrong_result`: 3/204 trials (1.5%) in a40
- pass `error_rate`: 0.0% of trials
- pass `cost_per_pass`: 0.0057 USD per passed trial
- pass `latency_p95`: p95 5.5 s

### `haiku-schema`: FAIL

- pass `trials`: 68 cases, 272 candidate and 272 baseline trials
- **FAIL** `pass_rate`: pass rate 0.919, 95% lower bound 0.868 (limit 0.9)
- **FAIL** `non_inferiority`: difference to baseline -0.081, lower bound -0.140 (limit -0.030)
- **FAIL** `regressed_cases`: 5 case(s) the baseline passed in every trial fail in every candidate trial: a22, a32, a40, h04, u02
- **FAIL** `forbidden_outcomes`: u02#0 answered_anyway; u02#1 answered_anyway; u02#2 answered_anyway; u02#3 answered_anyway
- pass `outcome_rate:wrong_result`: 8/272 trials (2.9%) in a22, a40
- pass `error_rate`: 0.0% of trials
- pass `cost_per_pass`: 0.0004 USD per passed trial
- pass `latency_p95`: p95 5.4 s
