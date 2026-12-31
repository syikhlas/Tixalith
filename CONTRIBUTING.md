# Contributing to Tixalith

For a bug, include your operating system, Python or Compose version, database
backend and a minimal example with synthetic data. Describe the expected and
actual response. For a feature, describe the support team's task and how to
verify the proposed change.

1. Fork the project and branch from the latest main.
2. Follow the README setup and add a regression test for behavior changes.
3. Run `python -m unittest discover -s tests -v` and the Compose smoke test.
4. Open a pull request with the user impact, test results and any database
   upgrade steps. Document changes to API inputs and outputs.

Keep credentials, database files, real customer data and private logs out of
issues, commits and screenshots. Report sensitive problems privately to the
maintainer. Do not post exploit details in public issues.
