### Pre-Flight Code Review Summary

- **Verdict**: [APPROVE / CHANGES REQUESTED]
- **Verification Gates**:
  - `poe code-quality`: [PASSED / FAILED]
  - `poe render-changed`: [PASSED / FAILED / N/A]
  - `prek run --all-files`: [PASSED / FAILED]

#### Prioritized Findings

- 🔴 **Critical**: [Bugs, race conditions, security, file:line + failing input]
- 🟠 **Design & Architecture**: [Layer/API issues, file:line + violated rule]
- 🟡 **Style & Typing**: [PEP 695, lint, diff comments, with file:line]
- 🔵 **Tests & Docs**: [Missing tests, hollow checks, or docs, with file:line]
