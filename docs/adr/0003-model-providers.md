# ADR 3: Put model providers behind one small interface

Status: accepted

## Context

The runtime needs a model that proposes tool calls. Two kinds of API cover most choices: Anthropic's
Messages API, and Chat Completions as offered by OpenAI and many self-hosted servers. They differ in
message layout, error behaviour, how they count cached tokens, and what has to be sent back.

## Decision

- **Official SDKs, one adapter each, no agent framework.** The loop, the limits and the policy stay
  in our code, where they can be tested without a model.
- **The SDKs do not retry. The runtime does.** Its retries are stored in PostgreSQL, so they survive a
  restart and do not occupy a worker while waiting. Two layers would multiply each other.
- **Answers are validated before use.** The adapter reads the raw body and checks the fields it
  relies on. An answer without token usage is refused, because the run could not be held to its
  budget. Tool arguments are only checked for being JSON here. The tool registry validates them
  against the schema, for every provider in the same way.
- **The conversation is rebuilt from the database for each turn**, with one exception. Anthropic signs
  the model's thinking and ties it to everything that came before it. The adapter therefore stores
  each turn as it was received, with a fingerprint of the request that produced it. It sends the turn
  back unchanged while that fingerprint still matches, and otherwise rebuilds it from the text and
  tool calls. The runtime stores this state without reading it.
- **A refusal goes to a person.** Anthropic can retry a refused request on another model. That is off,
  because a refused support ticket deserves a look and the cost should belong to one known model.

## Consequences

- A new provider is one class. Tests run both adapters through the same cases against a local server.
- Prices are a dated table in the code, or one environment variable. They need care when they change.
- Responses are not streamed, so an operator sees a turn when it is finished.
- Removing old tool results to save space also costs the model its earlier thinking, and the cached
  prompt from that point on.
