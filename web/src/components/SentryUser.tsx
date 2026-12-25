import { useAuth0 } from "@auth0/auth0-react";
import * as Sentry from "@sentry/react";
import { useEffect, useRef } from "react";
import { useCurrentUser } from "../hooks/useCurrentUser";

export default function SentryUser() {
  const { isAuthenticated, isLoading, user } = useAuth0();
  const { data, isSuccess } = useCurrentUser();
  const previousId = useRef<number | undefined>(undefined);

  // Never attribute a cached profile to a different Auth0 session.
  const member =
    isAuthenticated && !isLoading && user?.sub && isSuccess && data?.auth0_user_id === user.sub
      ? data
      : undefined;
  const id = member?.id;
  const name = member?.name;

  useEffect(() => {
    if (previousId.current !== undefined && previousId.current !== id) {
      // Discard the old account's pending recording before buffering another.
      const replay = Sentry.getReplay();
      if (replay) {
        void replay.stop({ flush: false }).then(() => replay.startBuffering());
      }
    }
    previousId.current = id;
    if (id === undefined) {
      Sentry.setUser(null);
      return;
    }
    Sentry.setUser({
      id: String(id),
      ...(name && !/[@|]/.test(name) ? { username: name } : {}),
    });
    return () => Sentry.setUser(null);
  }, [id, name]);

  return null;
}
