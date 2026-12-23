# Lessons for building verifiers from traces

Lessons the study points to, on its four controlled families and six natural case studies, with model-proposed labels;
none is tested beyond these tasks. Item 9 comes instead from CMA-v2, an audit of the labels' blind spots (D85; paper
Appendix J), which suggests it without testing it. *That audit is post hoc, exploratory (not pre-specified).* Each
item names its evidence and its caveat; section, table and figure numbers refer to the draft that `paper/main.tex`
builds.

1. **Grade every generated verifier on the reference solution and on a no-op before you use it.** A verifier that
   fails the reference is wrong about the task, and one that gives every candidate the same outcome cannot tell
   candidates apart. *Evidence:* CS-01's first-request verifier fails 12 of its 14 checks on the reference, exactly
   those that encode the request the correction retracted (§3.1, Figure 1). The audit of its audited twin (C2) failed
   with the reference not passing, and C2 was frozen as it stood (§3.2; D27). In the natural run the reference gate
   drops C1 in NP-03, NP-05, NP-18, NP-19 and NP-20 and C3 in NP-03, NP-05, NP-18 and NP-19, and the repository tests
   pass every candidate, the unchanged base included, in NP-03, NP-05, NP-19 and NP-20 (§5, §7; Table 47 in App. G).
   *Caveat:* in the natural arm the reference is the addressing commit, not an oracle, and a gate settles every
   disagreement in the reference's favour.
2. **Passing the reference is not coverage: check that the verifier tests what the correction added.** *Evidence:* in
   CS-03 and CS-04 the first-request verifier passes the reference, so a gate keeps it, and it accepts 14 of the 17
   correction violators; none of its checks (14 in CS-03, 12 in CS-04) maps to the requirement they break, under
   either of two model mappers, the agents that map each recovered requirement to the reference contract's (§3.1,
   Table 4). Mapping each check to a requirement list that includes the correction, as the study's mappers do against
   the reference contract (Table 11 in App. D), shows that gap before any candidate is graded. *Caveat:* this reads
   the secondary, reference-gated view in two families. *That reading is post hoc, exploratory (not pre-specified).*
3. **Rebuild the task from the whole session, not the first request.** *Evidence:* verifiers from the first request
   (C1, which no cited pipeline builds as such) accept 24 of the 27 agent-made violators, verifiers from the whole
   session none (§3.1). *Caveat:* largely fixed by construction, and the labels' reference checks share a model
   family, the reference diff and the requirements with the whole-session verifiers. An initial-only contract can
   already hold the correction: CS-02's covers everything its correction adds. *The reading of the natural case
   studies' near misses is post hoc, exploratory (not pre-specified).* In them the correction-aware verifiers (C3, C4)
   accept near misses that the label rule marks invalid for breaking a correction requirement in NP-04 and NP-19, and
   B2 does in both (§7).
4. **Keep the agent's added tests apart from the repository's own when a final-state suite is the verifier.**
   *Evidence:* at the reference state the repository tests reject 34 of the 50 valid attempts. *The split by origin,
   as in the pilot, is post hoc, exploratory (not pre-specified).* All 34 come through the 40 checks the session agent
   added; the base commit's 2,179 checks reject none, but alone pass 17 of the 29 invalid attempts (§3.3; Table 16 in
   App. E), which the added checks reject, as C3, C4 and B2 do. By what the failing added checks test, as CMA-v2's
   two blind mappers (model agents given no verdict or label) class them, 17 of the 34 fail only checks of choices
   that no statement fixes, 13 a check of behaviour that the base and the reference share, and 4 a check tied to the
   first request's acronym rule (Appendix J). *Caveat:* the base tests are the label rule's regression norm, so under
   that rule they cannot reject a valid attempt.
5. **Do not expect an audit that attacks a verifier from its own contract to add a missing requirement, and check
   what its revisions pin down.** *Evidence:* the audit changed no outcome of the first-request verifier (C2 equals
   C1 on every attempt); in CS-03, C4's one revision added 2 checks that fix the answers for all-caps words that
   contain digits or an apostrophe or that underscores join to other words, inputs that the reference checks avoid and
   C4's contract does not mention; they caused 6 false rejections, each on the all-caps contractions (§3.2; D62). In
   the construction pilot it changed one held-out outcome (§4). *Caveat:* one audit design (`audit:v1`), and on false
   acceptance C3 left it little room: C3's only false acceptances are 2 regression-only CS-02 attempts.
6. **Compare against a plain transcript-to-tests baseline.** *Evidence:* B2, written from the transcript (its
   generator also had the base and the reference diff) without a contract, tied the correction-aware contracts (C3,
   C4) on false acceptance, accepting the same 2 regression-only CS-02 attempts (2/29), with 2/50 false rejections
   (§3.2). *Caveat:* four families cannot show equivalence, and no scenario has several or conflicting corrections,
   where contracts might matter most (§7).
7. **Withhold the correction to get agent-made negatives, and count distinct behaviours, not attempts.** *Evidence:*
   fresh agents given only the first request made 27 correction violators in 40 attempts, which form 4 outcome
   patterns within their families (§1, §3.1). *Caveat:* these tasks are easy: under the label rule every analysed
   attempt that saw the correction solved its task (32 of 39 under CMA-v2's preservation-norm sensitivity). That
   sensitivity also labels invalid each valid attempt that fails a test which the session agent added and which the
   base and the reference both pass. Every violator comes from an attempt that never saw the correction, so the
   whole-session verifiers' acceptance of none of the 27 is measured on such attempts only; no attempt that saw the
   correction broke it.
8. **Treat the grader as an attack surface.** *Evidence:* the study's reviews found paths by which candidate code
   could forge a grade (a module shadowing the standard library, an `encodings` package, an `ast.py` on the error
   path), and Harbor's world-writable reward directory gave two reward-planting probes 1.0 under the earlier exporter.
   Each path now has a regression probe (the grader paths: App. C and `results/runs/README.md`; the reward directory:
   App. C, D51, D52 and `results/harbor_validation/tc-harbor-export-0.3.0/summary.json`). *Caveat:*
   within one call, code that the snippet runs still controls what that call reports, and the in-process B1 baseline
   can be forged.
9. **Give the label rule a witness that is not written from the stated requirements.** *Evidence:* *CMA-v2 is
   post hoc, exploratory (not pre-specified).* In it, the labels and every requirement-list verifier accept the 11
   valid CS-02 attempts that change a behaviour the base and the reference share, which only the session agent's added
   tests reject: those tests are the witness here, a check that rejects a change that the labels and the list
   verifiers accept. Differential execution against the reference, on inputs where the base and the reference agree,
   finds exactly those 11, with probes chosen from the names of those tests (Appendix J;
   `results/analyses/mutation-audit-v2/`). *Caveat:* one family and one behaviour, model-written witnesses and probes,
   and a difference from the base is not by itself a violation: in CS-03 the labels accept generic mutants (mechanical
   mutations of the lines the reference added, aimed at no requirement) that C1, C2 and B2 reject, and the same probe
   flags a reading of the request to keep acronyms.
