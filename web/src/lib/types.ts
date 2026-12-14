import type { components } from "./api-schema";

type Schemas = components["schemas"];

export type Token = Schemas["TokenResponse"];
export type Operator = Schemas["OperatorResponse"];
export type Role = Operator["role"];
export type Environment = Schemas["EnvironmentResponse"];
export type TicketPage = Schemas["Page_TicketSummary_"];
export type TicketDetail = Schemas["TicketDetail"];
export type TicketStatus = Schemas["TicketStatus"];
