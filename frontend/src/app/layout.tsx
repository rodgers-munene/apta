import type { Metadata, Viewport } from "next";
import { Geist, Geist_Mono } from "next/font/google";
import Link from "next/link";

import { ShortcutsButton } from "@/components/ShortcutsButton";
import { ActivityRail, SystemStatus } from "@/components/SystemStatus";
import { UserMenu } from "@/components/UserMenu";
import "./globals.css";
import { Providers } from "./providers";

const geistSans = Geist({ variable: "--font-geist-sans", subsets: ["latin"] });
const geistMono = Geist_Mono({ variable: "--font-geist-mono", subsets: ["latin"] });

export const metadata: Metadata = {
  title: "Apta",
  description: "Human-in-the-loop job application pipeline",
};

export const viewport: Viewport = { width: "device-width", initialScale: 1 };

const NAV = [
  ["/", "Queue"],
  ["/applications", "Applications"],
  ["/ingest", "Ingestion"],
  ["/settings", "Settings"],
  ["/help", "Help"],
] as const;

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body className={`${geistSans.variable} ${geistMono.variable} font-sans antialiased flex h-dvh flex-col`}>
        <Providers>
          <header className="relative flex shrink-0 flex-wrap items-center gap-x-4 border-b border-border px-4 sm:h-10">
            <Link href="/" className="touch flex items-center font-semibold max-sm:h-11">
              Apta
            </Link>
            {/* On a phone the links get a row of their own, and scroll sideways if they must. */}
            <nav
              data-scroll-x
              className="flex gap-3 text-fg-muted max-sm:order-last max-sm:-mx-4 max-sm:w-[calc(100%+2rem)] max-sm:overflow-x-auto max-sm:border-t max-sm:border-border max-sm:px-2"
            >
              {NAV.map(([href, label]) => (
                <Link key={href} href={href} className="touch flex shrink-0 items-center hover:text-fg max-sm:px-2">
                  {label}
                </Link>
              ))}
            </nav>
            <SystemStatus />
            <ShortcutsButton />
            <UserMenu />
            <ActivityRail />
          </header>
          <main className="min-h-0 flex-1">{children}</main>
        </Providers>
      </body>
    </html>
  );
}
