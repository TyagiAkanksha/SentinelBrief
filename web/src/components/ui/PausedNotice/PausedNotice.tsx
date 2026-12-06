import type { JSX } from "react";
import { Pause } from "lucide-react";

import { formatDay } from "@/lib/format";

import type { PausedNoticeProps } from "./interface";

export function PausedNotice({ since }: PausedNoticeProps): JSX.Element | null {
  if (since === null) {
    return null;
  }
  return (
    <div role="status" className="border-b border-border bg-accent-soft text-sm text-text">
      <div className="mx-auto flex max-w-5xl items-start gap-2 px-4 py-2 sm:px-6">
        <Pause className="mt-0.5 size-4 shrink-0 text-accent" aria-hidden />
        <p>
          Paused since <time dateTime={since}>{formatDay(since)}</time> — the honeypot is off, so no
          new alerts are arriving. Everything shown was collected before then.
        </p>
      </div>
    </div>
  );
}
