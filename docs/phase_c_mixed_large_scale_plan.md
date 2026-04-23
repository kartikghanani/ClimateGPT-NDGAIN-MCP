# Phase C — Mixed-Batch and Large-Scale Testing Plan
Version: Sprint4_FinalValidation_v5

## Goal
Validate the full 23-tool ClimateGPT + MCP system under realistic, mixed, and large-scale prompt conditions after Phase B deep validation.

## Why Phase C
Phase B deeply validated the 5 new tools and removed the main routing and answer-grounding failures.  
Phase C now moves to final system-level validation.

This phase is designed to answer:
1. Can the harness choose the correct tool under realistic mixed prompts?
2. Does the full 23-tool system remain stable at larger scale?
3. Do answers remain grounded to tool outputs?
4. Do the added tools improve coverage and usefulness without causing major routing confusion?

## Phase C Structure

### Part C1 — Mixed-Batch Testing
Target:
- 30 prompts

Purpose:
- test realistic prompts with less direct wording
- test routing when more than one tool family could seem relevant
- test grounded answer quality in multi-signal prompts

Prompt groups:
- country + explanation
- rank + explanation
- region + summary
- peer + interpretation
- profile + drivers
- metadata / operational mixed prompts

### Part C2 — Large-Scale Testing
Target:
- 200 prompts total

Split:
- Batch A: 100 questions
- Batch B: 100 questions

#### Batch A
Recommended mix:
- 50 standard
- 30 edge
- 20 invalid

Purpose:
- broad stable coverage
- regression check
- full tool-family exercise

#### Batch B
Recommended mix:
- 30 realistic standard
- 40 mixed / ambiguous
- 30 invalid / stress

Purpose:
- ambiguity testing
- routing pressure testing
- large-inventory stability check

### Part C3 — Full 23-Tool Coverage Check
Purpose:
- ensure all 23 tools have representative final validation coverage

Rule:
- every tool should have at least one successful representative case
- edge and invalid coverage should be added where relevant

## Execution Method
Automated execution:
- use existing harness batch mode
- source file: `tests/tool_use_cases.json`

Manual review layer:
- record whether execution succeeded
- record whether answer was useful
- record whether answer was clear
- record whether answer stayed grounded to tool output
- assign final status and failure category

## Output Files
Primary input:
- `tests/tool_use_cases.json`

Manual review:
- `tests/phase_c_manual_review_results.csv`

Coverage tracking:
- `tests/phase_c_tool_coverage_matrix.csv`

Auto-generated:
- `tests/results/test_run_<timestamp>.json`
- `tests/results/test_run_<timestamp>.csv`

## Success Criteria
Phase C is successful if:
- all 23 tools have representative coverage
- no new hard failure cluster appears
- large-scale run remains stable
- answers stay grounded
- remaining issues are only polish, readability, or deployment confirmation

## Reporting Use
After Phase C, results will be used to create:
1. the final testing report
2. the teammate handoff zip package
3. final partner/demo summary material

---

# Phase C1 — Mixed-Batch Results Summary

## Run Information
- Total prompts run: **30**
- Source file: `tests/tool_use_cases.json`
- Result files generated:
  - `test_run_2026-04-17_at_06-42-35_PM.json`
  - `test_run_2026-04-17_at_06-42-35_PM.csv`

## Overall Mixed-Batch Results
- **PASS:** 25
- **PASS WITH NOTE:** 4
- **FAIL:** 1
- **Routing match:** 29 / 30 = **96.7%**
- **Operational success (PASS + PASS WITH NOTE):** 29 / 30 = **96.7%**

## What Worked Well
The mixed-batch run showed that the harness is now broadly stable under realistic prompt wording. Most prompts:
- selected the correct primary tool
- executed successfully
- returned grounded final answers
- remained clear and useful to an end user

The following tool groups performed especially well in this run:
- regional summaries
- peer-country retrieval
- country profiles
- data status / metadata prompts
- ranking and trend tools
- explanation and driver tools

This is an important result because Phase C was designed to move beyond simple single-tool prompts and check whether the 23-tool system still behaves correctly under more natural user questions.

## Main Failure Found
### C-MX-10
**Prompt:**  
Compare India, Bangladesh, and Pakistan on vulnerability in 2023.

**Expected tool:**  
`compare_countries_indicator`

**What happened:**  
This was the only real failure in the mixed-batch run. The harness did not route the prompt correctly into the three-country comparison path. Instead, it only attempted country lookup steps and failed before reaching the comparison tool. The final answer was:
- “Could not resolve country name(s): India, Bangladesh”

**Interpretation:**  
This indicates that the harness still has a parsing/routing weakness for three-country comparison prompts under mixed wording.

**Status:**  
FAIL

**Failure category:**  
`routing_issue`

## PASS WITH NOTE Cases

### C-MX-06
**Prompt:**  
Compare India and Bangladesh in 2023 and explain why one is more vulnerable than the other.

**What happened:**  
The result was correct and grounded, but the actual tool path was longer than expected:
- `lookup_iso3`
- `lookup_iso3`
- `compare_country_explanations`
- `compare_countries_indicator`

**Interpretation:**  
Operationally this worked well, but it should be recorded as a note because the run used a more complex chained path than the single expected primary tool.

**Status:**  
PASS WITH NOTE

**Failure category:**  
`multi_step_tool_path`

---

### C-MX-17
**Prompt:**  
Show India’s 2023 driver profile.

**What happened:**  
The main output was useful and grounded, but the final line added a slightly more interpretive explanation about the gain score and climate resilience than was strictly necessary.

**Interpretation:**  
This is not a core failure. It is an answer-quality note.

**Status:**  
PASS WITH NOTE

**Failure category:**  
`answer_quality_drift`

---

### C-MX-25
**Prompt:**  
Show compact 2023 profiles for these 20 countries: India, Bangladesh, Pakistan, Sri Lanka, Nepal, Bhutan, Maldives, Afghanistan, Chad, Niger, Sudan, Kenya, Somalia, Ethiopia, Rwanda, Uganda, Tanzania, Ghana, Nigeria, Senegal.

**What happened:**  
The tool executed successfully and returned most of the requested profiles, but Bangladesh was incorrectly normalized as `BDG`, so the output showed:
- `requested=20`
- `found=19`
- `not_found=BDG`

**Interpretation:**  
This is a normalization regression in a larger mixed-batch country list, not a full execution failure.

**Status:**  
PASS WITH NOTE

**Failure category:**  
`normalization_issue`

---

### C-MX-26
**Prompt:**  
List the valid adaptation indicators available in the dataset.

**What happened:**  
The prompt routed to the correct tool, but the deployed behavior still returned:
- “There are no valid adaptation indicators available in the dataset.”

**Interpretation:**  
This is acceptable operationally, but not the final desired behavior. The server-side validation fix has been implemented locally, but the VM deployment confirmation is still pending.

**Status:**  
PASS WITH NOTE

**Failure category:**  
`deployment_confirmation_pending`

---

## Tool-Level Takeaways from Mixed-Batch Run

### Strong Areas
The following tools or tool families showed strong behavior under mixed prompts:
- `get_regional_summary`
- `find_peer_countries`
- `batch_country_profiles`
- `get_data_status`
- `get_indicator_value`
- `get_indicator_rank`
- `get_indicator_timeseries`
- `top_countries_by_indicator`
- `get_country_breakdown`
- `get_most_vulnerable_countries`
- `get_high_risk_countries`
- `get_top_improvers_by_indicator`
- `get_worsening_countries_by_indicator`
- `get_country_driver_profile`
- `get_sector_deep_dive`
- `explain_country_risk`
- `get_vulnerability_drivers`
- `get_readiness_drivers`
- `lookup_iso3`

### Main Remaining Weaknesses Exposed by Mixed-Batch
The mixed-batch run did not reveal a broad new failure cluster. Instead, it exposed a narrow set of remaining issues:
1. three-country comparison parsing/routing
2. long-list country normalization regression
3. one answer-quality drift case
4. pending VM confirmation for the locally implemented `list_indicators` validation fix

## Partner-Feedback Alignment
This mixed-batch run responds well to partner feedback because it goes beyond easy direct prompts and shows:
- how individual tools behave under more realistic wording
- where the newly added tools are helping
- that most tools remain stable even under mixed prompt conditions
- that the remaining issues are narrow and diagnosable, not broad system instability

The results also support the partner’s concern that larger tool inventories can create routing complexity. The only real FAIL in this set came from a more complex multi-country comparison prompt, which is exactly the type of issue that broader Phase C testing is meant to surface.

---

# Phase C2 — Large-Scale Batch A Results Summary

## Run Information
- Total prompts run: **100**
- Source file: `tests/tool_use_cases.json`
- Result files generated:
  - `test_run_2026-04-17_at_07-07-53_PM.json`
  - `test_run_2026-04-17_at_07-07-53_PM.csv`

## Overall Batch A Results
- **Routing match:** 91 / 100 = **91.0%**
- **Routing mismatch:** 9 / 100 = **9.0%**
- **Standard prompts matched:** 48 / 50 = **96.0%**
- **Edge prompts matched:** 27 / 30 = **90.0%**
- **Invalid prompts matched:** 16 / 20 = **80.0%**
- **Average latency:** **5.05s**
- **Median latency:** **4.13s**
- **Maximum observed latency:** **32.26s**

## What Worked Well
Batch A showed that the full tool inventory remains broadly stable under larger-scale testing. Most of the following tool families performed well:
- regional summary tools
- peer-country tools
- status / metadata tools
- trend and ranking tools
- single-country explanation and driver tools
- profile and sector drill-down tools
- indicator lookup and rank retrieval
- ingest/status operations

This is important because Batch A was designed to test broad coverage across the full 23-tool system rather than only easy direct prompts.

## Main Failure Pattern
The clearest weakness in Batch A was still **multi-country comparison parsing**, especially for 3-country and 4-country prompts.

### Comparison failures concentrated in:
- `C-LS-A-008`
- `C-LS-A-044`
- `C-LS-A-064`
- `C-LS-A-084`
- `C-LS-A-100`

These cases failed before reaching `compare_countries_indicator`, usually after incomplete country resolution.

**Interpretation:**  
This confirms that multi-country comparison parsing remains the strongest unresolved routing weakness in the harness.

## Other Important Issues in Batch A

### 1. Timeout on large batch profile request
**Case:** `C-LS-A-072`

**What happened:**  
The 20-country batch profile request failed with:
- `504 Gateway Time-out`

**Interpretation:**  
This is a real execution reliability issue under heavier prompt conditions, not just a routing mismatch.

---

### 2. Readiness-only explanation prompt drift
**Case:** `C-LS-A-068`

**Expected tool:**  
`explain_country_risk`

**Actual path:**  
`get_readiness_drivers`

**What happened:**  
The answer was still useful and grounded, but the harness narrowed the prompt into readiness-driver behavior rather than the broader explanation path.

**Interpretation:**  
This is a routing drift / tool-selection drift issue rather than a full failure.

---

### 3. Invalid prompts sometimes handled well without clean tool-path logging
**Cases:**
- `C-LS-A-081`
- `C-LS-A-092`

**What happened:**  
The user-facing answers were acceptable and correctly communicated invalid country/year behavior, but the run recorded empty `tool_path`, which creates a routing mismatch under strict evaluation.

**Interpretation:**  
These cases are operationally acceptable for the end user, but weak under strict batch-evaluation logic.

---

### 4. Poor invalid-answer quality in some explanation/breakdown cases
**Cases:**
- `C-LS-A-086`
- `C-LS-A-088`
- `C-LS-A-093`

**What happened:**  
The tool path was often reached, but the final answer quality was weak:
- too generic
- too vague
- or essentially empty

**Interpretation:**  
These are not broad system crashes, but they matter because partner feedback specifically asked for quality analysis, not just routing counts.

## Tool-Level Takeaways from Batch A

### Strong Batch A areas
The following tools or tool families looked strong in large-scale testing:
- `get_regional_summary`
- `find_peer_countries`
- `get_data_status`
- `list_indicators`
- `get_indicator_value`
- `get_indicator_timeseries`
- `get_country_breakdown`
- `get_country_driver_profile`
- `get_sector_deep_dive`
- `get_vulnerability_drivers`
- `get_readiness_drivers`
- `ingest_ndgain_data`
- `top_countries_by_indicator`
- `batch_country_profiles` mostly
- `get_indicator_rank`

### Main Batch A weaknesses
The main remaining weaknesses were:
1. multi-country comparison routing
2. one execution timeout on a large batch profile prompt
3. some invalid prompts that were user-acceptable but not routed/logged in the clean expected path
4. some explanation/breakdown outputs that were too vague under invalid conditions

## Partner-Feedback Alignment
Batch A gives stronger partner-facing evidence because it shows:
- broad per-tool behavior under a 100-question run
- where the system is strong
- where added tools genuinely help
- where larger tool inventory still introduces complexity
- that invalid and stress prompts were included, not just pass-friendly prompts

This directly supports Rein’s request for:
- tool-level analysis
- evidence about whether the added tools helped
- harder cases, not only easy cases
- useful interpretation of results rather than raw logs

---

# Phase C3 — Large-Scale Batch B Results Summary

## Run Information
- Total prompts run: **100**
- Source file: `tests/tool_use_cases.json`
- Result files generated:
  - `test_run_2026-04-17_at_07-30-41_PM.json`
  - `test_run_2026-04-17_at_07-30-41_PM.csv`

## Overall Batch B Results
- **Routing match:** 80 / 100 = **80.0%**
- **Routing mismatch:** 20 / 100 = **20.0%**
- **Standard prompts matched:** 27 / 30 = **90.0%**
- **Mixed prompts matched:** 30 / 40 = **75.0%**
- **Invalid prompts matched:** 23 / 30 = **76.7%**
- **Average latency:** **5.60s**
- **Median latency:** **4.62s**
- **Maximum observed latency:** **32.92s**

## What Batch B Was Designed To Do
Batch B was intentionally harder than Batch A. It focused more on:
- ambiguous phrasing
- mixed and multi-step wording
- multi-country comparisons
- invalid and stress cases
- quality of failure handling, not just whether a response was returned

Because of that, a lower routing score here is expected and useful. Batch B was meant to expose the harness under pressure rather than produce an easy pass rate.

## Main Failure Pattern
The strongest failure cluster in Batch B was again **comparison routing**, especially:
- multi-country comparison prompts
- compare + explain prompts
- prompts where the harness should have stayed within the specified comparison set but instead drifted to global ranking or generic comparison behavior

### Main failing comparison cases
- `C-LS-B-019`
- `C-LS-B-032`
- `C-LS-B-033`
- `C-LS-B-034`
- `C-LS-B-047`
- `C-LS-B-048`
- `C-LS-B-061`
- `C-LS-B-062`
- `C-LS-B-074`
- `C-LS-B-083`
- `C-LS-B-090`
- `C-LS-B-100`

**Interpretation:**  
Batch B confirms that comparison routing is the biggest remaining structural weakness in the system.

## Other Important Issues in Batch B

### 1. Hallucination-style invalid answer for future year
**Case:** `C-LS-B-072`

**Prompt:**  
What was India’s readiness score in 2050?

**What happened:**  
The model returned a specific 2050 readiness value without a tool path.

**Interpretation:**  
This is one of the most serious invalid-case failures in Phase C because it is not just a routing miss — it is unsupported output that appears factual.

---

### 2. Hallucination-style invalid answer for Atlantis peer query
**Case:** `C-LS-B-086`

**Prompt:**  
Which countries are closest to Atlantis in 2023?

**What happened:**  
The system did not use a valid ND-GAIN tool path and instead answered about the mythical island Atlantis.

**Interpretation:**  
This is another important failure because it shows the harness can still fall outside grounded ND-GAIN behavior under some invalid prompts.

---

### 3. Weak invalid-answer quality for several validly routed prompts
**Cases:**
- `C-LS-B-075`
- `C-LS-B-076`
- `C-LS-B-078`
- `C-LS-B-084`
- `C-LS-B-091`
- `C-LS-B-093`
- `C-LS-B-094`
- `C-LS-B-095`
- `C-LS-B-096`

**What happened:**  
In these cases, the tool path was often correct, but the final answer quality was still poor:
- generic stub-like output
- unsupported invented behavior
- empty output
- overly vague invalid handling

**Interpretation:**  
These results matter because they show that routing alone is not enough. Some tools still need stronger invalid-case output control.

---

### 4. Mixed prompt incompleteness
**Cases:**
- `C-LS-B-038`
- `C-LS-B-039`
- `C-LS-B-040`
- `C-LS-B-052`

**What happened:**  
The system returned grounded outputs, but some mixed prompts were only partially satisfied. For example:
- profiles were returned but no pattern summary was given
- climate-risk “story” prompts were too short
- explanation of gain-score relationship was incomplete

**Interpretation:**  
These are not hard failures, but they matter for end-user usefulness and partner-facing quality analysis.

## Tool-Level Takeaways from Batch B

### Stronger areas in Batch B
These remained relatively stable:
- `batch_country_profiles`
- `get_country_breakdown`
- `get_sector_deep_dive`
- `get_data_status`
- `get_regional_summary`
- `get_vulnerability_drivers`
- `get_readiness_drivers`
- `ingest_ndgain_data`
- `lookup_iso3` on valid prompts
- `get_indicator_rank` on valid prompts

### Weaker areas in Batch B
The biggest weak areas were:
1. `compare_countries_indicator`
2. `compare_country_explanations`
3. invalid-case control for some tools
4. hallucination-style handling when invalid prompts escape the expected tool path
5. some mixed prompts with only partial answer completion

## Partner-Feedback Alignment
Batch B is important because it gives the strongest evidence that:
- the testing was not biased toward easy prompts
- ambiguous and invalid prompts were intentionally included
- individual tool weaknesses can now be identified clearly
- the cost of a larger tool inventory is visible in comparison-heavy routing
- the newly added tools are still valuable, even though some routing and invalid-handling weaknesses remain

This directly addresses Rein’s concern that testing should not just show overall success, but should analyze how individual tools behave and whether adding more tools introduces tradeoffs.

---

# Combined Phase C Results Summary

## Total Phase C Volume
- **Mixed-Batch:** 30 prompts
- **Batch A:** 100 prompts
- **Batch B:** 100 prompts
- **Total Phase C prompts:** **230**

## Combined Overall Routing Performance
- Total routing matches across Phase C: **200 / 230**
- Total routing mismatches across Phase C: **30 / 230**
- **Overall Phase C routing match:** **87.0%**

## Combined Routing Snapshot
- Mixed-Batch routing match: **96.7%**
- Batch A routing match: **91.0%**
- Batch B routing match: **80.0%**

## Combined Interpretation
Across all three parts of Phase C:
- the system is strongest on single-country, regional, profile, sector, status, and driver prompts
- the main structural weakness is still multi-country comparison routing
- invalid handling is often acceptable, but not consistently strong
- some tools return grounded but incomplete answers for more open-ended mixed prompts
- the newer tools have clearly improved system coverage and usefulness, especially for:
  - regional summaries
  - peer-country search
  - batch profiles
  - metadata/data-status questions
  - indicator discovery

## Most Important Final Phase C Finding
The biggest remaining unresolved weakness is:

**multi-country comparison routing and explanation behavior under mixed or invalid prompts**

That weakness appears consistently in:
- Mixed-Batch
- Batch A
- Batch B

This makes it the clearest candidate for focused improvement after Phase C.

---

# Current Phase C Status

## Completed
- Phase C plan created
- mixed-batch set designed and executed
- mixed-batch manual review file updated
- mixed-batch coverage matrix updated
- Large-Scale Batch A designed and executed
- Batch A results reviewed and analyzed
- Large-Scale Batch B designed and executed
- Batch B results reviewed and analyzed

## Current Quantitative Snapshot

### Mixed-Batch
- Total prompts: **30**
- PASS: **25**
- PASS WITH NOTE: **4**
- FAIL: **1**
- Routing match: **96.7%**

### Large-Scale Batch A
- Total prompts: **100**
- Routing match: **91.0%**
- Standard prompt routing match: **96.0%**
- Edge prompt routing match: **90.0%**
- Invalid prompt routing match: **80.0%**

### Large-Scale Batch B
- Total prompts: **100**
- Routing match: **80.0%**
- Standard prompt routing match: **90.0%**
- Mixed prompt routing match: **75.0%**
- Invalid prompt routing match: **76.7%**

### Full Phase C Total
- Total prompts: **230**
- Phase C now includes:
  - realistic mixed prompts
  - broad tool coverage
  - edge prompts
  - invalid prompts
  - stress prompts
  - partner-feedback-aligned tool-level analysis

## Final Phase C Takeaway
Phase C was successful in its main purpose:
- it proved that the overall system is broadly functional
- it showed that the expanded tool inventory adds real value
- it identified the main remaining weak areas with enough evidence to discuss them honestly in the final testing report

The system is now best described as:
- **strong for most single-country, regional, metadata, profile, and driver tasks**
- **moderately reliable for mixed prompts**
- **still weak for multi-country comparison routing and some invalid-case control**

## Next
- freeze the final manual review CSV
- freeze the final tool coverage matrix
- create the full testing report
