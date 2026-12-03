# Architecture

Reflects the code in `app/` as built. Arrows are data flow.

```mermaid
flowchart LR
    subgraph Input
        CSV[data/raw/cloudnova_invoices.csv<br/>5,125 dirty rows]
        CFG[config.yaml<br/>prices · FX · maps · as-of date]
    end

    subgraph Pipeline["python -m app build  (app/pipeline.py)"]
        L[load_raw<br/>trim, empty→NULL] --> N[normalize<br/>parsing.py: amounts, dates,<br/>categories, emails, FX→USD, MRR]
        N --> D[dedupe<br/>exact drop + status precedence]
        D --> R[derive_revenue<br/>is_recognized, net revenue]
        R --> A[build_accounts<br/>account_name, latest invoice]
        A --> V[validate<br/>PK, NOT NULL, FK]
    end

    subgraph Store
        DB[(DuckDB<br/>invoices · accounts)]
        DQ[dq_report.json]
    end

    subgraph Query["python -m app ask / demo  (app/agent.py)"]
        Q[/question/] --> W{write intent?}
        W -- yes --> X[refuse]
        W -- no --> M{mode}
        M -- offline --> GR[golden.py router<br/>vetted SQL templates]
        M -- llm --> LLM[llm.py · OpenAI<br/>schema + rules + golden examples]
        GR --> G[guardrails.py<br/>1 SELECT · allow-listed tables · LIMIT]
        LLM --> G
        G --> E[db.py<br/>read-only, timeout]
        E -- DuckDB error --> LLM
        E --> F[format_answer<br/>numbers from rows only]
        F --> OUT[/answer + SQL + assumptions/]
    end

    CSV --> L
    CFG -.-> N
    CFG -.-> D
    V --> DB
    V --> DQ
    DB --> E
    DB -. schema .-> LLM

    subgraph Evals["python -m evals"]
        REF[derive_expected.py<br/>independent pandas reference] -.frozen values.-> CASES[cases.yaml]
        CASES --> RUN[runner → PASS/FAIL/XFAIL]
    end
    RUN --> Q
```
