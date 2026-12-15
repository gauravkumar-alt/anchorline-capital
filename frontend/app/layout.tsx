import "./globals.css";
import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "Anchorline Capital — Paper Trading Desk",
  description: "Autonomous news-driven paper-trading system (Alpaca Paper).",
  robots: { index: false, follow: false },
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className="font-sans antialiased">{children}</body>
    </html>
  );
}
