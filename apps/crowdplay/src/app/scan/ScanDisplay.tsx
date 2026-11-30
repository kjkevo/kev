"use client";

import { useEffect, useState } from "react";
import { MenuScanCode } from "@/components/ScanCards";

/** The QR sized to fit the screen (a phone-sized tablet up to a big TV). */
export function ScanDisplay() {
  const [size, setSize] = useState(300);
  useEffect(() => {
    const fit = () => setSize(Math.max(180, Math.min(560, Math.floor(Math.min(window.innerWidth - 120, window.innerHeight - 430)))));
    fit();
    window.addEventListener("resize", fit);
    return () => window.removeEventListener("resize", fit);
  }, []);
  return <MenuScanCode size={size} />;
}
