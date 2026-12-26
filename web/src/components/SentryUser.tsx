import { useAuth0 } from "@auth0/auth0-react";
import * as Sentry from "@sentry/react";
import { useEffect } from "react";
import { useCurrentUser } from "../hooks/useCurrentUser";

export default function SentryUser() {
  const { isAuthenticated, isLoading, user } = useAuth0();
  const { data, isSuccess } = useCurrentUser();

  // Never attribute a cached profile to a different Auth0 session.
  const member =
    isAuthenticated && !isLoading && user?.sub && isSuccess && data?.auth0_user_id === user.sub
      ? data
      : undefined;
  const id = member?.id;
  const name = member?.name;

  useEffect(() => {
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
