import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "SAP Cloud",
  description: "Structural Analysis & AI Design Studio",
};

export default function RootLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
