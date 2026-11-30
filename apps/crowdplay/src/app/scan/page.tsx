/* eslint-disable @next/next/no-img-element -- small static logo */
import { ScanDisplay } from "./ScanDisplay";

export const metadata = { title: "Slimpse: Scan to play" };

/**
 * The bar's QR code display on its own (for a TV or a tablet on the bar):
 * the logo, the name and today's check-in code, nothing else. Scanning it
 * opens the games menu on the phone. Use ?venue=<slug>; a new screen needs
 * the bar's setup link once (&pair=<screen secret>).
 */
export default function ScanPage() {
  return (
    <main className="min-h-screen flex flex-col items-center justify-center gap-4 bg-gradient-to-b from-indigo-950 via-purple-950 to-black text-white px-4 py-6 text-center">
      <img src="/slimpse-logo.png" alt="" width={192} height={208} className="w-16 sm:w-24 h-auto drop-shadow-[0_0_24px_rgba(168,85,247,0.45)]" />
      <h1 className="text-4xl sm:text-6xl font-black tracking-tight">
        Slim<span className="text-amber-400">pse</span>
      </h1>
      <ScanDisplay />
    </main>
  );
}
