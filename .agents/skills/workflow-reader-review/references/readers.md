# Reader Catalog for Content Review

Use these five reader kinds to review articles, lessons, and pages on `bwrob.dev`.
Each reader evaluates the page with a distinct background, goal, and skepticism.

## Reader Index

| Reader                              | Core Focus                                                         | Profile File                                             |
| :---------------------------------- | :----------------------------------------------------------------- | :------------------------------------------------------- |
| **The Python Academy Learner**      | Mental models, skipped steps, unexplained syntax, runnable code    | [python-learner.md](./python-learner.md)                 |
| **The Senior Python Engineer**      | Python 3.12+ idioms, typing precision, runtime edge cases          | [senior-python-engineer.md](./senior-python-engineer.md) |
| **The Quant & Risk Practitioner**   | Market conventions, instrument realism, numerical and vendor traps | [quant-practitioner.md](./quant-practitioner.md)         |
| **The Data & Performance Engineer** | Memory footprint, columnar vs row trade-offs, honest benchmarks    | [data-systems-engineer.md](./data-systems-engineer.md)   |
| **The Skimming Practitioner**       | Opening hook, heading clarity, visual roadmap, copy-paste speed    | [skimming-practitioner.md](./skimming-practitioner.md)   |

## Pairing Guide by Content Category

Match the reader set to the article category in `AGENTS.md`:

- **`Python Academy` & `Career`**: Dispatch **The Python Academy Learner** and **The
  Skimming Practitioner**.
- **`Python Recipes` & `Design Patterns`**: Dispatch **The Senior Python Engineer**,
  **The Python Academy Learner**, and **The Skimming Practitioner**.
- **`Financial Markets`**: Dispatch **The Quant & Risk Practitioner**, **The Senior
  Python Engineer**, and **The Skimming Practitioner**.
- **`Data Science` & `Performance`**: Dispatch **The Data & Performance Engineer**, **The
  Senior Python Engineer**, and **The Skimming Practitioner**.
- **`Dev Env`**: Dispatch **The Skimming Practitioner** and **The Senior Python
  Engineer**.
- **Full Audit**: Dispatch all five readers when a post crosses domains (such as Python
  architecture applied to quantitative finance and Polars benchmarks).
