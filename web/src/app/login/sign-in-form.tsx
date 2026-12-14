"use client";

import { useActionState } from "react";

import { signIn } from "./actions";

export function SignInForm({ next }: { next: string }) {
  const [state, action, pending] = useActionState(signIn, { email: "", error: null });
  return (
    <form action={action} className="stack">
      <input type="hidden" name="next" value={next} />
      {/* Always present, so that screen readers announce what is put into it. */}
      <div role="alert">{state.error && <p className="notice notice-bad">{state.error}</p>}</div>
      <div className="field">
        <label htmlFor="email">Email</label>
        <input
          id="email"
          name="email"
          type="email"
          autoComplete="username"
          defaultValue={state.email}
          maxLength={254}
          required
        />
      </div>
      <div className="field">
        <label htmlFor="password">Password</label>
        <input
          id="password"
          name="password"
          type="password"
          autoComplete="current-password"
          maxLength={200}
          required
        />
      </div>
      <button type="submit" className="button" disabled={pending}>
        {pending ? "Signing in…" : "Sign in"}
      </button>
    </form>
  );
}
