import type { Metadata } from "next";
import type { ReactNode } from "react";
import "./globals.css";

export const metadata: Metadata = {
  title: "Bing Ranking Checker — Local Microsoft Edge Search",
  description:
    "Isolated local-first Microsoft Bing organic ranking checker powered by installed Microsoft Edge.",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body className="antialiased">{children}</body>
    </html>
  );
}
