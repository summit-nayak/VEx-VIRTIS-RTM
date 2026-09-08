# Dataset Registry

Dataset roles:

DEVELOPMENT
BENCHMARK
VALIDATION
HELD_OUT
PRIMARY_SCIENCE

| Dataset ID | Instrument | Product IDs | Region | Role | Used for tuning? | Raw checksum recorded? | Notes |
| ---------- | ---------- | ----------- | ------ | ---- | ----------------- | ----------------------- | ----- |

Rules:

1. Raw product identifiers are immutable.
2. HELD_OUT products cannot be used for parameter tuning.
3. Changing a HELD_OUT designation requires DECISIONS.md documentation.
4. Every published figure must ultimately trace to registered data products.
5. Derived files must record their parent raw products.

No datasets have been registered yet. `data/raw/` is currently empty; populate this table before any product is used in a BENCHMARK, VALIDATION, HELD_OUT or PRIMARY_SCIENCE role.
