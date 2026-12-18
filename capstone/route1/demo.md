# Demo: the skills pack on relay (five minutes)

1. **The problem.** The pack was written on Northstar. Is it worth anything on code it never saw? (30 s)
2. **Before.** `python3 -m checkers.m18.check scorecard` on the bare relay: 0 of 4. (30 s)
3. **The run.** The chart layer: the prompt, Claude's plan with the worker it could not probe, and its report that the
   policy never ran. (90 s)
4. **What broke, and the fix.** A worker running as root passed the house policy 13 of 13; after the fix it fails 3
   rules, and Northstar's charts still pass 14 of 14. A stopped worker paged nobody; after the fix it pages in 96 s. (60 s)
5. **The scorecard.** The four lines as they are now. (30 s)
6. **The contract and the plan.** `pack-session` at L2, Meera as owner, what L3 needs, week 1 on another
   repository. (60 s)
