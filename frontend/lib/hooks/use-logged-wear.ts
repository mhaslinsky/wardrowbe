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

// A wear logged on a screen that is being left, for the next one to ask about.
let handedOn: LoggedWear | null = null;

/** The wear just logged on this screen, or on the one that led here. */
export function useLoggedWear() {
  const [wear, setWear] = useState<LoggedWear | null>(null);

  useEffect(() => {
    if (!handedOn) return;
    setWear(handedOn);
    handedOn = null;
  }, []);

  /** With `leaving`, the next screen shows the question instead. */
  const logged = (reply: WearReply, day: string, leaving = false) => {
    if (!reply.wear_id || reply.already_logged) return;
    const next = { wearId: reply.wear_id, day };
    if (leaving) handedOn = next;
    else setWear(next);
  };

  return { wear, logged };
}
