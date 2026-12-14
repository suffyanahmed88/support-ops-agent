import type { Metadata, Viewport } from "next";

import "./globals.css";

export const metadata: Metadata = {
  title: { default: "Support operations", template: "%s · Support operations" },
  robots: { index: false, follow: false },
};

export const viewport: Viewport = { themeColor: "#14342b" };

// Every page needs the nonce of its own request, see src/proxy.ts.
export const dynamic = "force-dynamic";

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
