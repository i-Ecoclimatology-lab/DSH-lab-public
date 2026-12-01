# Agent Note: Subagent settlement states the route it ran on

Status: implemented

English | [中文](2026-11-29-subagent-settlement-route.zh.md)

## Problem

A finished subagent reported its outcome and its closing text, never the model that produced it. The durable `subagent/descriptor` event records `agentModel` only for continuable children, and it is log-only: it never enters model history. A one-shot child therefore left no model-visible trace at all, so a parent asked which model ran a task could only guess from a label, a price table, or nothing.

Two failure modes made that guess expensive. A caller who mistyped a route identifier (a display name such as GPT-6.1 Sol written as `github-copilot/gpt-6.1`, missing the `-sol` suffix) received `child LLM route … is not allowed for this Session`, a message that names neither the allowed routes nor the near miss, so the caller reported the user's model preference as unusable instead of correcting the id. And when the route did resolve, nothing in the settlement said so, which left "the child ran on the requested model" unverifiable after the fact.

## Decision

The local capture of a child's terminal result now includes the route its Agent recorded, and the settlement notice states it.

- `SubagentResult.route` carries the child's `agent.model.current()` selection. A backend that cannot observe a route leaves it absent rather than guessing, so an external provider never invents one.
- The settlement summary appends `It ran on <provider>/<model>.` to every stop reason, before the closing text, so a parent cannot read a finished task without also reading the model that ran it.
- The 120-character bound on `source.summary` (the collapsed row) may cut that sentence; the message content and the Session log carry it in full.
- A rejected explicit route now lists the routes the Session allows, plus the closest one when the requested id is a prefix of, or extends, an allowed id.

## Alternatives considered

- **Extend the durable `subagent/descriptor` to one-shot children.** Rejected for this change: the descriptor is versioned and folded verbatim, so widening it is a format migration, while the settlement notice already reaches the parent and the log.
- **Resolve display names to route ids automatically.** Rejected: a fuzzy match in the route layer would silently run a different model than the caller asked for, which is precisely the outcome the policy forbids.
- **Keep the rejection message terse and rely on the caller to query the catalog again.** Rejected: it costs another round trip, and the observed failure was a caller that gave up instead of re-querying.

## Consequences

Every local child now reports its route at settlement, and the route is visible in the Session log. External backends report none, so a parent must not read silence as "the default model". The remedy text grows the rejection message by one clause per allowed route, capped at twenty plus a remainder count, which is bounded and only appears on failure.