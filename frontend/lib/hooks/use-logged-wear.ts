import { usePathname } from 'next/navigation';
import { useEffect, useState } from 'react';

export interface LoggedWear {
  wearId: string;
  day: string;
}

/** What the routes that log a wear say about it. */
export interface WearReply {
  wear_id?: string | null;
  already_logged?: boolean;
}

// A wear logged on a screen that is being left, for the one at `path` to ask about.
let handedOn: { wear: LoggedWear; path: string } | null = null;

/** Drops a wear handed on once any other page than its own is opened. */
export function useDropHandedOnWear() {
  const path = usePathname();
  useEffect(() => {
    if (handedOn?.path !== path) handedOn = null;
  }, [path]);
}

/** The wears logged on the screen at `path`, or on the one that led here, newest first. */
export function useLoggedWear(path: string) {
  const [wears, setWears] = useState<LoggedWear[]>([]);

  useEffect(() => {
    if (handedOn?.path !== path) return;
    const { wear } = handedOn;
    handedOn = null;
    setWears((earlier) => [wear, ...earlier]);
  }, [path]);

  /** With `nextPath`, the screen there shows the question instead. */
  const logged = (reply: WearReply, day: string, nextPath?: string) => {
    if (!reply.wear_id || reply.already_logged) return;
    const wear = { wearId: reply.wear_id, day };
    if (nextPath) handedOn = { wear, path: nextPath };
    else setWears((earlier) => [wear, ...earlier]);
  };

  return { wear: wears[0] ?? null, wears, logged };
}
