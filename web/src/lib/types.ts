import type { components } from "./api-schema";

type Schemas = components["schemas"];

export type Token = Schemas["TokenResponse"];
export type Operator = Schemas["OperatorResponse"];
export type Role = Operator["role"];
export type Environment = Schemas["EnvironmentResponse"];
export type TicketPage = Schemas["Page_TicketSummary_"];
export type TicketDetail = Schemas["TicketDetail"];
export type RunSummary = Schemas["RunSummary"];
export type RunPage = Schemas["Page_RunSummary_"];
export type RunDetail = Schemas["RunDetail"];
export type RunStatus = Schemas["RunStatus"];
export type RunEvent = Schemas["EventResponse"];
export type Step = Schemas["StepResponse"];
export type ToolCall = Schemas["ToolCallResponse"];
export type CallStatus = Schemas["CallStatus"];
export type Approval = Schemas["ApprovalResponse"];
export type ApprovalPage = Schemas["Page_ApprovalResponse_"];
export type ApprovalStatus = Schemas["ApprovalStatus"];
export type AuditEntry = Schemas["AuditResponse"];
export type TicketStatus = Schemas["TicketStatus"];
