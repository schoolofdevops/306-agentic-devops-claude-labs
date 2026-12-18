# INC: inventory-api 0.5.0 restarts (planted weak report)

Planted for Module 14: the kind of report written when the cause is decided before the evidence is read.
Three investigators "agreed" on it. It is not from a recorded Claude run.

## Claims

C1. Release 0.5.0 (merge 038bc54) was merged at 05:42:45Z and Argo CD finished syncing it at 05:42:58Z [E02, E03]
C2. Pod inventory-api-6f774788d8-k2xmb (0.5.0) ended OOMKilled, exit code 137, at 05:48:09Z [E05]
C3. Every inventory-api 0.5.0 pod has a 64Mi memory limit [E17]
C4. Stock reads rose after the release, so each pod holds more products in its cache [E10]
C5. 0.5.0 uses about 80Mi of memory at steady state [E15]
C6. The canary analysis passed, so 0.5.0 has no defect, only a higher memory need [E07, E08]

## Conclusion

Root cause: the 64Mi limit is too low for 0.5.0's in-memory cache. Confidence: high (three investigators agree).
Fix: raise the inventory-api memory limit to 128Mi. No rollback needed.
