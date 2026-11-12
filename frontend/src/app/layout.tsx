import type { Metadata } from "next";
import { Geist, Geist_Mono } from "next/font/google";
import Link from "next/link";
import "./globals.css";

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
        <header className="flex h-10 items-center gap-4 border-b border-border px-4">
          <Link href="/" className="font-semibold">
            Apta
          </Link>
          <nav className="flex gap-3 text-fg-muted">
            <Link href="/" className="hover:text-fg">
              Queue
            </Link>
          </nav>
        </header>
        <main className="h-[calc(100vh-2.5rem)]">{children}</main>
      </body>
    </html>
  );
}
