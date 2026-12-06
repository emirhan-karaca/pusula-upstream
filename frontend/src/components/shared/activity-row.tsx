import { Check, Info, LoaderCircle, X } from "lucide-react";

import type { ActivityEvent } from "@/lib/types";
import { cn } from "@/lib/utils";

const statusStyles = {
  success: "bg-success-soft text-success",
  blocked: "bg-danger-soft text-danger",
  error: "bg-danger-soft text-danger",
  working: "bg-opportunity-soft text-opportunity",
  info: "bg-paper-deep text-ink-2",
};

export function ActivityRow({
  event,
  compact = false,
}: {
  event: ActivityEvent;
  compact?: boolean;
}) {
  const Icon =
    event.status === "blocked" || event.status === "error"
      ? X
      : event.status === "working"
        ? LoaderCircle
        : event.status === "info"
          ? Info
          : Check;

  return (
    <div className={cn("flex gap-2.5 border-b border-line/70 py-2.5", compact && "py-2")}>
      <span
        className={cn(
          "mt-0.5 grid size-5 shrink-0 place-items-center rounded-full",
          statusStyles[event.status],
        )}
      >
        <Icon
          className={cn("size-3", event.status === "working" && "animate-spin")}
          strokeWidth={2.4}
        />
      </span>
      <div className="min-w-0 flex-1">
        <p className={cn("text-[0.82rem] leading-5 text-ink", compact && "text-[0.78rem] leading-[1.35]") }>
          {event.message}
        </p>
        <div className="mt-1 flex flex-wrap gap-x-1.5 font-mono text-[0.62rem] leading-4 text-ink-3">
          <span>{event.actor}</span>
          {event.tool ? <span>· {event.tool}</span> : null}
          {event.model ? <span className="text-ink-2">· {event.model}</span> : null}
          <span>· {event.time}</span>
        </div>
      </div>
    </div>
  );
}
