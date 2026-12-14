import type { Metadata } from "next";

import { safeReturnPath } from "@/lib/return-path";

import { SignInForm } from "./sign-in-form";

export const metadata: Metadata = { title: "Sign in" };

export default async function SignInPage({ searchParams }: PageProps<"/login">) {
  const { next, expired } = await searchParams;
  return (
    <main className="solo">
      <h1>Support operations</h1>
      {expired ? (
        <p className="notice" role="status">
          Your session has ended. Sign in again to continue where you were.
        </p>
      ) : (
        <p>Sign in to review tickets, agent runs and approvals.</p>
      )}
      <SignInForm next={safeReturnPath(next)} />
    </main>
  );
}
