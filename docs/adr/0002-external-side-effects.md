# ADR 2: Record the intent, then call the gateway with a fixed idempotency key

Status: accepted

## Context

A refund changes a system we do not control. No transaction covers both our database and the payment
provider, so a crash can always fall between the payment and our record of it. Calling first risks
paying twice. Recording success first risks telling a customer about a refund that never happened.

## Decision

1. In one transaction: lock the customer and the order, evaluate the policy, count the amount against
   the order, insert a `pending` refund with the key `refund-<tool call id>`, and move the call to
   `executing`.
2. With no transaction open: call the gateway, with a timeout.
3. In another transaction: record the result.

Recovery finds the call in `executing` and repeats step 2 with a request built only from the stored
record. A refusal releases the amount. An unclear answer, such as a timeout, is never treated as a
failure: it is retried with the same key, and after the last retry the refund is `unresolved` and the
amount stays reserved.

## Alternatives

- **Treat a timeout as a failure.** The model would see an error and might propose the refund again
  as a new call with a new key. That is how double refunds happen.
- **A general outbox table and dispatcher.** Useful with many kinds of effects. With one, the tool
  call and the refund row already form the outbox.

## Consequences

- Authorising and reserving are atomic, so concurrent runs cannot both use up the same limit.
- Safety across a crash depends on the gateway honouring idempotency keys for longer than our
  retries last. The `PaymentGateway` contract states this, and every implementation must meet it.
- Unresolved refunds need a person. That is deliberate: guessing is worse.
- Replies and escalations only touch our database and skip all of this. Actually sending email will
  need the same protocol.
