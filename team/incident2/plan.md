Decision: team, split by source
Role: change-reader reads E02, E03, E04, E06, E08 (what was merged, applied and served)
Role: platform-reader reads E05, E07, E09, E12, E13, E14 (pods, probes, logs)
Role: reviewer reads the handoff and only the files each claim cites
Handoff: claims, one per line, each with its evidence file IDs; no conclusion and no ticket
Stop when: one change explains the stopped reads with timing and a mechanism shown in a file and the probe timeouts are explained or ruled out; or both readers say inconclusive and name the missing evidence
