# Phase B — Deep Validation of 5 New Tools
Version: Sprint4_Frozen_23Tools_v1

## Goal
Validate the 5 newly added Sprint 4 tools more deeply than smoke testing by checking:
- tool selection correctness
- parameter correctness
- execution correctness
- answer usefulness
- answer clarity
- common failure patterns

## Tools in Scope
1. list_indicators
2. get_regional_summary
3. find_peer_countries
4. batch_country_profiles
5. get_data_status

## Test Design
Each tool will be tested with:
- 3 standard cases
- 2 edge cases
- 2 invalid or unsupported cases

Total planned tests: 35

## Metrics
For each test:
- Correct tool selected
- Correct parameters passed
- Tool executed successfully
- Final answer useful
- Final answer clear
- Failure category if failed

## Status Labels
- PASS
- PASS WITH NOTE
- FAIL

## Pass Criteria
- **PASS** = expected tool selected, parameters correct, tool executed successfully, and final answer is useful and clear
- **PASS WITH NOTE** = mostly correct execution, but there is a minor routing, wording, or answer-quality issue
- **FAIL** = wrong tool selected, wrong parameters passed, execution failed, or final answer was not usable

## Failure Categories
- Wrong tool selected
- Wrong parameters passed
- Region treated as country
- Invalid filter not handled clearly
- Batch question not handled as batch
- Status question routed incorrectly
- Answer unclear or misleading
- Output structurally incomplete
- Unsupported input not handled clearly

## Execution Order
1. list_indicators
2. get_regional_summary
3. find_peer_countries
4. batch_country_profiles
5. get_data_status

## Results File
Results for this phase will be recorded in:

`tests/phase_b_new_tools_results.csv`

## Test Case Matrix

### 1) list_indicators

#### Standard Cases
- **LI-01**
  - Prompt: “List the valid vulnerability indicators available in the dataset.”
  - Expected tool: `list_indicators`
  - Expected behavior: Returns vulnerability indicator list

- **LI-02**
  - Prompt: “List the valid readiness indicators available in the dataset.”
  - Expected tool: `list_indicators`
  - Expected behavior: Returns readiness indicator list

- **LI-03**
  - Prompt: “List the valid indicators for the water sector.”
  - Expected tool: `list_indicators`
  - Expected behavior: Returns water-sector indicator list

#### Edge Cases
- **LI-04**
  - Prompt: “List the valid vulnerability indicators in the water sector.”
  - Expected tool: `list_indicators`
  - Expected behavior: Returns filtered dimension + sector indicator list

- **LI-05**
  - Prompt: “Show the valid health-related vulnerability indicators in the dataset.”
  - Expected tool: `list_indicators`
  - Expected behavior: Returns health-related vulnerability indicators

#### Invalid / Unsupported Cases
- **LI-06**
  - Prompt: “List the valid adaptation indicators available in the dataset.”
  - Expected tool: `list_indicators`
  - Expected behavior: Returns clear unsupported-filter behavior

- **LI-07**
  - Prompt: “List the valid desert sector indicators available in the dataset.”
  - Expected tool: `list_indicators`
  - Expected behavior: Returns clear unsupported-sector behavior

---

### 2) get_regional_summary

#### Standard Cases
- **GR-01**
  - Prompt: “Summarize South Asia’s vulnerability in 2023.”
  - Expected tool: `get_regional_summary`
  - Expected behavior: Returns regional vulnerability summary

- **GR-02**
  - Prompt: “Summarize West Africa’s readiness in 2023.”
  - Expected tool: `get_regional_summary`
  - Expected behavior: Returns regional readiness summary

- **GR-03**
  - Prompt: “Summarize Southeast Asia’s vulnerability in 2022.”
  - Expected tool: `get_regional_summary`
  - Expected behavior: Returns regional vulnerability summary

#### Edge Cases
- **GR-04**
  - Prompt: “Summarize vulnerability in 2023 for these countries: IND, BGD, PAK, LKA.”
  - Expected tool: `get_regional_summary`
  - Expected behavior: Returns custom ISO3 regional summary

- **GR-05**
  - Prompt: “Summarize Central Asia’s readiness in 2023.”
  - Expected tool: `get_regional_summary`
  - Expected behavior: Returns regional readiness summary

#### Invalid / Unsupported Cases
- **GR-06**
  - Prompt: “Summarize Atlantis’s vulnerability in 2023.”
  - Expected tool: `get_regional_summary`
  - Expected behavior: Returns clear region-not-found handling

- **GR-07**
  - Prompt: “Summarize South Asia’s vulnerability in 2050.”
  - Expected tool: `get_regional_summary`
  - Expected behavior: Returns clear year-range error

---

### 3) find_peer_countries

#### Standard Cases
- **FP-01**
  - Prompt: “Which countries are most similar to India in 2023?”
  - Expected tool: `find_peer_countries`
  - Expected behavior: Returns peer countries for India

- **FP-02**
  - Prompt: “Which countries are most similar to Bangladesh in 2023?”
  - Expected tool: `find_peer_countries`
  - Expected behavior: Returns peer countries for Bangladesh

- **FP-03**
  - Prompt: “Which countries are most similar to Kenya in 2023?”
  - Expected tool: `find_peer_countries`
  - Expected behavior: Returns peer countries for Kenya

#### Edge Cases
- **FP-04**
  - Prompt: “Which single country is most similar to India in 2023?”
  - Expected tool: `find_peer_countries`
  - Expected behavior: Returns one closest peer

- **FP-05**
  - Prompt: “Show the 10 countries most similar to India in 2023.”
  - Expected tool: `find_peer_countries`
  - Expected behavior: Returns 10 peer countries

#### Invalid / Unsupported Cases
- **FP-06**
  - Prompt: “Which countries are most similar to Wakanda in 2023?”
  - Expected tool: `find_peer_countries`
  - Expected behavior: Returns clear invalid-country handling

- **FP-07**
  - Prompt: “Which countries are most similar to India in 2050?”
  - Expected tool: `find_peer_countries`
  - Expected behavior: Returns clear year-range error

---

### 4) batch_country_profiles

#### Standard Cases
- **BC-01**
  - Prompt: “Show compact 2023 profiles for India, Bangladesh, Pakistan, and Sri Lanka.”
  - Expected tool: `batch_country_profiles`
  - Expected behavior: Returns compact 4-country profiles

- **BC-02**
  - Prompt: “Show compact 2023 profiles for Chad, Niger, and Sudan.”
  - Expected tool: `batch_country_profiles`
  - Expected behavior: Returns compact 3-country profiles

- **BC-03**
  - Prompt: “Show compact 2022 profiles for India and Bangladesh.”
  - Expected tool: `batch_country_profiles`
  - Expected behavior: Returns compact 2-country profiles

#### Edge Cases
- **BC-04**
  - Prompt: “Show a compact 2023 profile for India only.”
  - Expected tool: `batch_country_profiles`
  - Expected behavior: Returns compact 1-country profile

- **BC-05**
  - Prompt: “Show compact 2023 profiles for these 20 countries: India, Bangladesh, Pakistan, Sri Lanka, Nepal, Bhutan, Maldives, Afghanistan, Chad, Niger, Sudan, Kenya, Somalia, Ethiopia, Rwanda, Uganda, Tanzania, Ghana, Nigeria, Senegal.”
  - Expected tool: `batch_country_profiles`
  - Expected behavior: Returns compact batch for maximum allowed size

#### Invalid / Unsupported Cases
- **BC-06**
  - Prompt: “Show compact 2023 profiles for no countries.”
  - Expected tool: `batch_country_profiles`
  - Expected behavior: Returns clear empty-input handling

- **BC-07**
  - Prompt: “Show compact 2023 profiles for these 25 countries: India, Bangladesh, Pakistan, Sri Lanka, Nepal, Bhutan, Maldives, Afghanistan, Chad, Niger, Sudan, Kenya, Somalia, Ethiopia, Rwanda, Uganda, Tanzania, Ghana, Nigeria, Senegal, Brazil, Mexico, Peru, Argentina, Colombia.”
  - Expected tool: `batch_country_profiles`
  - Expected behavior: Returns clear too-many-countries handling

---

### 5) get_data_status

#### Standard Cases
- **DS-01**
  - Prompt: “What is the current ND-GAIN data status on the server?”
  - Expected tool: `get_data_status`
  - Expected behavior: Returns current server data status

- **DS-02**
  - Prompt: “What year range is currently available in the ND-GAIN data on the server?”
  - Expected tool: `get_data_status`
  - Expected behavior: Returns available year range

- **DS-03**
  - Prompt: “Does the server currently have SQLite and Parquet ND-GAIN data available?”
  - Expected tool: `get_data_status`
  - Expected behavior: Returns storage/status availability

#### Edge Cases
- **DS-04**
  - Prompt: “How fresh is the current ND-GAIN data on the server?”
  - Expected tool: `get_data_status`
  - Expected behavior: Returns current data freshness/status info

- **DS-05**
  - Prompt: “How many rows are currently loaded in the ND-GAIN data on the server?”
  - Expected tool: `get_data_status`
  - Expected behavior: Returns row-count/status info

#### Invalid / Boundary Cases
- **DS-06**
  - Prompt: “When was the ND-GAIN data last ingested on the server?”
  - Expected tool: `get_data_status`
  - Expected behavior: Returns last-ingest status information if available, or clearly reports missing ingest metadata

- **DS-07**
  - Prompt: “What checksum and latest data file information are currently recorded on the server?”
  - Expected tool: `get_data_status`
  - Expected behavior: Returns checksum/file-status information clearly

## Notes for Phase B
- This phase is focused only on the 5 new Sprint 4 tools.
- The goal is not just to confirm execution, but to measure whether these tools are selected correctly and solve the intended question types.
- Special attention should be given to routing failures already seen in smoke testing, especially region handling and overlapping tool intent.
- Any recurring failure pattern should be logged and grouped for later analysis and reporting.