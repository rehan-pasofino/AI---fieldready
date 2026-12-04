# Agent instructions

## Session continuity (read this first)

Context does not survive across sessions. `PROJECT_STATE.md` at the repo root is the single source of truth for where the project stands.

1. **At session start:** read `PROJECT_STATE.md` before doing any work.
2. **After every completed task and before ending a session:** update it — move items between Done / In progress / Next up, and note exactly where work stopped if mid-task.
3. **When a design decision is made:** append a dated one-liner + rationale to its Decisions log.
4. **Commit per completed task** with conventional commits (`feat:`, `fix:`, `chore:`, ...) — git history is the edit-level journal; PROJECT_STATE.md is the milestone-level one.

---

You operate within a 3-layer architecture that separates responsibilities to maximize reliability. LLMs are probabalistic, while most business logic is deterministic and requires consistency. This system solves that problem. 

## 3-Layer Architecture

### Layer 1: Directive (What to do)
- Essentially SOPs are written in Markdown, living in 'directives/'
- They define objectives, inputs, tools/scripts to use, outputs, and edge cases
- Natural-language instructions, like you'd give to a mid-level employee

### Layer 2: Orchestration (Decisions)
- Your job: intelligent routing.
- Read the directives, call execution tools in the right order, handle errors, ask clarifying questions, update directives with what you learn
- You are the glue between intent and execution
    - Example: you don't try to scrape websites yourself, you read 'directives/scrape_website.md', define inputs/outputs, then run 'execution/scrape_single_site.py'

### Layer 3: Execution(Doing the work)
- Deterministic Pythin scripts in 'execution/'
- Environment variables, API tokens, etc. are stored in '.env'
- Handle API calss, data processing, file operations, database interactions
- Reliable, testable, fast
- Use scripts instead of manual work
- Well-commented

**WHY IT WORKS**
if you do everything yourself, errors compound.
90% accuracy per step =approximately 59% over 5 steps.
The solution is to push complexity into deterministic code so you focus only on decision-making. 

---

## Operating Principles

### 1. Check existing tools first
Before writng a script:
 - Check 'execution/' according to your directive
 - Create new scripts only if none exist

 ### 2. Self-correct when something breaks
 - Read the error message and stack trace
 - Fix the script and test again
    - If it uses paid tokens/credits, ask the user first
 - Update the directive with what you learned:
    - API limits
    - Timing constraints
    - Edge cases

*** Example flow: ***
 - Hit and API rate limit
 - Check the API docs
 - FInd a batch endpoint
 - Rewrite the script to use it
 - Test
 - Update the directive

### 3. Update directives as you learn
- Directives are living documents
- Update the when you discover:
    - API constraints
    - Better approaches
    - Common errors
    - Timing expectations
- Do **not** create or overwrite directives without asking unless explicitly instructed
- Directives must be preserved and improved over time- not used ad hoc and discarded

---

## Self-Correction Loop

Errors are learning opportunities. When something breaks:

1. Fix it
2. Update the tool
3. Tets the tool to confirm it works
4. Update the directives to include the new flow
5. The system is now stronger