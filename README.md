# Loan Application Process Intelligence & Optimization
Run in order:
    python 01_generate_event_log.py      # 13,000 fake loan cases -> loans.db
    python 03_mining_and_survival.py     # runs 02_sql_analysis.sql, pm4py, Kaplan-Meier, Cox -> results/
    python 04_simulation.py              # SimPy model, validation, what-if scenarios -> results/
    python 05_build_report.py            # builds Loan_Process_Report.xlsx
Requires: pip install pandas numpy scipy matplotlib openpyxl pm4py lifelines simpy
(pm4py is AGPL-licensed: fine for learning/portfolio use.)
