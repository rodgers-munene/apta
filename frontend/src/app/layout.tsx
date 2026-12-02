import type { Metadata } from "next";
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

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body className={`${geistSans.variable} ${geistMono.variable} font-sans antialiased`}>
        <Providers>
          <header className="relative flex h-10 items-center gap-4 border-b border-border px-4">
            <Link href="/" className="font-semibold">
              Apta
            </Link>
            <nav className="flex gap-3 text-fg-muted">
              <Link href="/" className="hover:text-fg">
                Queue
              </Link>
              <Link href="/applications" className="hover:text-fg">
                Applications
              </Link>
              <Link href="/ingest" className="hover:text-fg">
                Ingestion
              </Link>
              <Link href="/settings" className="hover:text-fg">
                Settings
              </Link>
            </nav>
            <SystemStatus />
            <ShortcutsButton />
            <UserMenu />
            <ActivityRail />
          </header>
          <main className="h-[calc(100vh-2.5rem)]">{children}</main>
        </Providers>
      </body>
    </html>
  );
}
