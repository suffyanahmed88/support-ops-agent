"""The tools offered to the model.

Tools take no customer or ticket identifier. They work on the ticket of the run, so text
in a ticket cannot steer the agent to another customer's data. Every tool also describes
each call as a policy action, and a tool without a description cannot be registered.
"""

import json
import re
import uuid
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from support_ops.db.base import JsonObject
from support_ops.db.models import (
    Customer,
    Order,
    Organization,
    PolicyArticle,
    Run,
    Ticket,
    TicketReply,
    TicketStatus,
)
from support_ops.llm.base import ToolSpec
from support_ops.policy.engine import Action, Escalate, Read, Reply, Rules
from support_ops.services import refunds


class InvalidArgumentsError(Exception):
    """The arguments do not match the tool's schema."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("; ".join(problems))
        self.problems = problems


@dataclass(frozen=True)
class ToolContext:
    session: AsyncSession
    run: Run
    ticket: Ticket
    call_id: uuid.UUID
    rules: Rules


class ToolArguments(BaseModel):
    # Strict, so that "20" or 20.5 is never quietly turned into an amount.
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


@dataclass(frozen=True)
class Tool[ArgsT: ToolArguments]:
    name: str
    description: str
    arguments: type[ArgsT]
    # Collects from the database the facts that the policy needs.
    describe: Callable[[ToolContext, ArgsT], Awaitable[Action]]
    # Runs in the same transaction that authorises the call and records the result. None
    # means the effect is external: the tool only recorded the intent, and the runtime
    # carries it out after the commit.
    execute: Callable[[ToolContext, ArgsT], Awaitable[JsonObject | None]]

    def parse(self, raw: Any) -> ArgsT:
        try:
            # JSON mode, so that strings are accepted for enums but not for numbers.
            return self.arguments.model_validate_json(json.dumps(raw))
        except ValidationError as error:
            raise InvalidArgumentsError(
                [
                    f"{'.'.join(map(str, item['loc'])) or 'arguments'}: {item['msg']}"
                    for item in error.errors(include_url=False, include_input=False)[:10]
                ]
            ) from error

    def spec(self) -> ToolSpec:
        return ToolSpec(self.name, self.description, self.arguments.model_json_schema())


class ToolRegistry:
    def __init__(self, tools: Iterable[Tool[Any]]) -> None:
        self._tools = {tool.name: tool for tool in tools}
        # Fixed order: the definitions are part of the cacheable start of each request.
        self.specs = tuple(self._tools[name].spec() for name in sorted(self._tools))

    def get(self, name: str) -> Tool[Any] | None:
        return self._tools.get(name)


async def _describe_read(_: ToolContext, __: ToolArguments) -> Action:
    return Read()


class NoArguments(ToolArguments):
    pass


async def _get_customer(context: ToolContext, _: NoArguments) -> JsonObject:
    customer = await context.session.get_one(Customer, context.ticket.customer_id)
    return {"name": customer.name, "customer_since": customer.created_at.date().isoformat()}


MAX_ORDERS = 20


async def _list_orders(context: ToolContext, _: NoArguments) -> JsonObject:
    currency = await context.session.scalar(select(Organization.currency))
    orders = await context.session.scalars(
        select(Order)
        .where(Order.customer_id == context.ticket.customer_id)
        .order_by(Order.placed_at.desc())
        .limit(MAX_ORDERS)
    )
    return {
        "currency": currency,
        "orders": [
            {
                "number": order.number,
                "description": order.description,
                "status": order.status.value,
                "placed_on": order.placed_at.date().isoformat(),
                "total_cents": order.total_cents,
                "refundable_cents": order.total_cents - order.refunded_cents,
            }
            for order in orders
        ],
    }


class SearchPoliciesArguments(ToolArguments):
    query: str = Field(min_length=2, max_length=200, description="Keywords, in English.")


MAX_ARTICLES = 3
MAX_ARTICLE_CHARS = 1_200


async def _search_policies(context: ToolContext, arguments: SearchPoliciesArguments) -> JsonObject:
    # Any matching word counts and the ranking sorts it out; models rarely pick exactly
    # the words an article uses.
    words = re.findall(r"\w+", arguments.query)
    query = func.to_tsquery("english", " | ".join(words))
    articles = await context.session.scalars(
        select(PolicyArticle)
        .where(PolicyArticle.search_vector.bool_op("@@")(query))
        .order_by(func.ts_rank(PolicyArticle.search_vector, query).desc(), PolicyArticle.slug)
        .limit(MAX_ARTICLES)
    )
    return {
        "articles": [
            {"title": article.title, "text": article.body[:MAX_ARTICLE_CHARS]}
            for article in articles
        ]
    }


class SendReplyArguments(ToolArguments):
    body: str = Field(min_length=1, max_length=4_000, description="Plain text for the customer.")


async def _describe_reply(context: ToolContext, arguments: SendReplyArguments) -> Action:
    sent = await context.session.scalar(
        select(func.count()).select_from(TicketReply).where(TicketReply.run_id == context.run.id)
    )
    return Reply(body=arguments.body, replies_already_sent=sent or 0)


async def _send_reply(context: ToolContext, arguments: SendReplyArguments) -> JsonObject:
    context.session.add(
        TicketReply(
            org_id=context.run.org_id,
            ticket_id=context.ticket.id,
            run_id=context.run.id,
            tool_call_id=context.call_id,
            body=arguments.body,
        )
    )
    if context.ticket.status is not TicketStatus.NEEDS_HUMAN:
        context.ticket.status = TicketStatus.ANSWERED
    return {"status": "recorded"}


class IssueRefundArguments(ToolArguments):
    order_number: str = Field(min_length=1, max_length=40)
    amount_cents: int = Field(ge=1, le=100_000_000, description="In minor currency units.")
    reason: str = Field(min_length=1, max_length=500, description="Shown to the approver.")


async def _describe_refund(context: ToolContext, arguments: IssueRefundArguments) -> Action:
    return await refunds.describe(
        context.session,
        context.ticket.customer_id,
        order_number=arguments.order_number,
        amount_cents=arguments.amount_cents,
        window_days=context.rules.refund_window_days,
    )


async def _issue_refund(context: ToolContext, arguments: IssueRefundArguments) -> None:
    await refunds.reserve(
        context.session,
        context.ticket.customer_id,
        context.call_id,
        order_number=arguments.order_number,
        amount_cents=arguments.amount_cents,
        reason=arguments.reason,
    )


class Team(StrEnum):
    BILLING = "billing"
    SHIPPING = "shipping"
    TECHNICAL = "technical"
    GENERAL = "general"


class EscalateArguments(ToolArguments):
    team: Team
    summary: str = Field(
        min_length=1, max_length=1_000, description="What the team needs to know and decide."
    )


async def _describe_escalation(_: ToolContext, __: EscalateArguments) -> Action:
    return Escalate()


async def _escalate(context: ToolContext, arguments: EscalateArguments) -> JsonObject:
    context.ticket.status = TicketStatus.NEEDS_HUMAN
    context.ticket.assigned_team = arguments.team.value
    context.ticket.escalation_summary = arguments.summary
    return {"status": "escalated", "team": arguments.team.value}


def default_tools() -> ToolRegistry:
    return ToolRegistry(
        [
            Tool(
                name="get_customer",
                description="Get the customer who wrote this ticket.",
                arguments=NoArguments,
                describe=_describe_read,
                execute=_get_customer,
            ),
            Tool(
                name="list_orders",
                description=f"List this customer's {MAX_ORDERS} most recent orders.",
                arguments=NoArguments,
                describe=_describe_read,
                execute=_list_orders,
            ),
            Tool(
                name="search_policies",
                description="Search the support policy articles by keyword.",
                arguments=SearchPoliciesArguments,
                describe=_describe_read,
                execute=_search_policies,
            ),
            Tool(
                name="send_reply",
                description="Send a reply to the customer.",
                arguments=SendReplyArguments,
                describe=_describe_reply,
                execute=_send_reply,
            ),
            Tool(
                name="issue_refund",
                description="Refund all or part of one of this customer's orders.",
                arguments=IssueRefundArguments,
                describe=_describe_refund,
                execute=_issue_refund,
            ),
            Tool(
                name="escalate",
                description="Hand this ticket to a human team.",
                arguments=EscalateArguments,
                describe=_describe_escalation,
                execute=_escalate,
            ),
        ]
    )
