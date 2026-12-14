# ADR 1: A small runtime of our own, with PostgreSQL as its only dependency

Status: accepted

## Context

A run can pause for hours while a person decides, and it has to survive a restart at any moment. Its
state, its event feed and the audit log must agree with each other. Workflow engines and agent
frameworks offer parts of this, usually with their own storage and their own idea of state.

## Decision

The runtime is a loop over an explicit state machine. The `runs` row is at once the state, the queue
entry and the lock. Workers claim runs with `FOR UPDATE SKIP LOCKED` and write a lease token to the
row. Each later transaction locks the row and compares the token before it writes anything.
`LISTEN/NOTIFY` wakes workers and event streams, and slow polling covers lost notifications.

No transaction is open while a model or a payment provider is being called.

## Alternatives

- **An agent framework.** It would save some code in the loop. The parts that matter here are
  authorisation, recovery and audit, and those would still be ours, now behind someone else's
  abstractions.
- **Redis or a message broker for the queue.** It adds a second system whose contents can disagree
  with the database. A run could be committed and never queued, or the other way round.
- **A workflow engine such as Temporal.** A good fit for larger systems. Here it would add a service
  to operate for a workflow with one kind of external effect.

## Consequences

- State, events, audit entries and queue position change in one transaction.
- The whole flow can be read in one file and tested against a real database.
- Throughput is limited by short transactions on one database. It has not been measured.
- We own the recovery logic. It is covered by tests that kill a real worker process, let leases
  expire, and run workers concurrently.
