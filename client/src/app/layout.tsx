import type { Metadata } from "next";
import type { ReactNode } from "react";
import "./globals.css";
import { BridgeProvider } from "@/lib/bridge/BridgeProvider";

export const metadata: Metadata = {
  title: "AutoDiag",
  description: "Agentic AI & 3D Digital Twin Vehicle Diagnostic Platform",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body className="bg-brand-black text-brand-text antialiased">
        <BridgeProvider>{children}</BridgeProvider>
      </body>
    </html>
  );
}
