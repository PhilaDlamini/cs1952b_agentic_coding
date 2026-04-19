
# Reflections

## Design choices needed
The main challenge in implementing anonymous grading is that it cannot be treated as a UI feature. It has to be enforced at the level of the data model, access control, and logging. If anonymity only exists in the interface, identity can still leak through file paths, metadata, logs, or URLs. So the requirement is infrastructural, not cosmetic. This reflects the idea that privacy is about controlling how data is used and exposed, not just hiding it on the surface.

A first key design decision is role-based access control (RBAC). The system needs to clearly distinguish between students, TAs, and instructors. TAs should be able to grade without access to student identities, while instructors retain full visibility for administrative purposes. This enforces least privilege and ensures anonymity does not depend on user behavior. More broadly, it reflects how privacy controls power asymmetries between different actors in a system (Véliz).

A second decision is separating identity from submission data. Submissions should be referenced using opaque identifiers (e.g., UUIDs) rather than names or student-linked file paths. The mapping between identity and submission should live in a restricted component, only accessible after grading or only by instructors. This prevents identity from leaking through storage structure or APIs, and acknowledges that data representations themselves can encode identity.

A third decision involves metadata and logging. Even if submissions are anonymized, identity can still leak through logs, timestamps, or file paths. Logging therefore needs to be role-aware: graders should only see anonymized identifiers, while instructors can access full logs for oversight. This highlights the tension between transparency and privacy in system design (Nguyen / Pasquale).

A fourth decision is controlling when identity is revealed. Anonymity should be built into the system workflow, with clear stages such as submitted → anonymized → graded → finalized → de-anonymized. The system must enforce these transitions strictly so identity cannot be accessed too early. This reflects that privacy is also about timing—when information becomes available—not just whether it exists (Rouvroy & Poullet).

That said, anonymity does not fully guarantee fairness. Even without names, graders may infer identity from writing style, topic choice, or prior familiarity. The system reduces bias, but does not eliminate it.

---------
## Critical reflection
Working with an AI coding agent changed my role in the development process. Instead of directly implementing the system, I was specifying intent, reviewing outputs, and correcting the agent’s default decisions. The core challenge shifted from “how do I build this?” to “what assumptions is the agent making, and do they actually match the requirements?”

In Part I, the agent was effective at quickly producing a working system. It introduced a structured backend with separate components for authentication, submissions, grading, and database management. These were reasonable design choices, but they were largely unprompted and reflected standard backend patterns rather than the specific needs of the assignment. While this made the system feel complete, it also reduced how critically I evaluated the design. Because everything worked, I was less likely to question whether the system met deeper requirements like security or privacy. This created a gap between functional correctness (the system works) and system-level correctness (the system is designed appropriately).

In Part II, when anonymous grading was introduced, that gap became clear. The agent initially implemented anonymity at the UI level—hiding names—while leaving the underlying data model unchanged. This did not actually enforce anonymity, since identity could still leak through storage, APIs, or logs.
To correct this, I had to be much more explicit. Instead of asking for “anonymous grading,” I had to specify where anonymity needed to be enforced: in storage (opaque IDs), in access control (RBAC), in API responses, and in logging. The agent only produced the intended design once these constraints were clearly defined. This showed that the agent optimizes for local task completion unless pushed to consider system-wide properties like privacy.

Another key realization was how easily working code can hide deeper issues. The system behaved correctly in normal use, so there were no obvious signs of failure. However, identity could still be inferred through metadata or structural patterns. The agent did not flag these risks, and the system itself did not make them visible. As a result, it was easy to assume the design was correct when it was not.

Overall, working with the agent shifted my role from implementation to constraint specification and critical review. The main skill was not writing code, but identifying where the agent’s default assumptions did not match the problem—and correcting them before they became embedded in the system.
