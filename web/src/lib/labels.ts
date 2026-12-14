import type { Tone } from "@/components/badge";

import type { TicketStatus } from "./types";

type Label = readonly [text: string, tone: Tone];

export const TICKET_STATUS: Record<TicketStatus, Label> = {
  open: ["Open", "info"],
  in_progress: ["In progress", "plain"],
  answered: ["Answered", "good"],
  needs_human: ["Needs a person", "warn"],
};
