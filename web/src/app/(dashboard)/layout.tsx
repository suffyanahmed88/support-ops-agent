import { signOut } from "@/app/login/actions";
import { currentEnvironment, currentOperator, hasRole } from "@/lib/session";

import { EnvironmentNotice } from "./environment-notice";
import { Navigation } from "./navigation";
import { SessionKeeper } from "./session-keeper";

export default async function DashboardLayout({ children }: LayoutProps<"/">) {
  const [operator, environment] = await Promise.all([currentOperator(), currentEnvironment()]);
  return (
    <>
      <a href="#content" className="skip-link">
        Skip to content
      </a>
      <header className="masthead">
        <div className="masthead-inner">
          <p className="brand">Support operations</p>
          <Navigation showAudit={hasRole(operator, "approver")} />
          <div className="who">
            <span>
              {operator.display_name} <span className="role">{operator.role}</span>
            </span>
            <form action={signOut}>
              <button type="submit" className="button button-quiet">
                Sign out
              </button>
            </form>
          </div>
        </div>
      </header>
      <EnvironmentNotice environment={environment} />
      <main id="content" tabIndex={-1}>
        {children}
      </main>
      <SessionKeeper />
    </>
  );
}
